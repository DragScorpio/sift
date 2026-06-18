"""Own implementation of the Drain log template miner.

Drain (He et al., FSE'17) builds a fixed-depth parse tree keyed on log length and leading tokens, then
matches each line to a log group by token similarity, creating a new template when similarity drops below
a threshold. This is the centerpiece "I built software, not a prompt" proof, so it is implemented from
scratch. ``drain3`` is permitted ONLY as a comparison baseline in the eval, never as the shipped miner.

Design (kept faithful to the paper, no domain-specific regex so it stays dataset-agnostic):

* **Length layer.** The first split is on token count, so only equal-length lines ever compare.
* **Prefix layers.** The next ``max_depth - 2`` layers descend on the leading tokens. A token that
  contains a digit is treated as the wildcard branch ``<*>`` — the paper's "preprocessing by removing
  tokens with numbers" idea, done structurally instead of with regex. A per-node fan-out cap also routes
  overflow tokens to the wildcard branch so the tree cannot explode on high-cardinality positions.
* **Leaf groups.** Each leaf holds log groups. Similarity is the fraction of positions where the
  template token equals the line token OR the template token is already a wildcard (the Drain ``simSeq``).
  On a match above ``sim_threshold`` the template absorbs the line: differing positions become ``<*>``.

Template ids are assigned ``E1, E2, ...`` in creation order. Because lines are processed in input order
and Python preserves insertion order throughout, the id -> template mapping is identical across runs on
the same input (the v0.1 stability acceptance criterion).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

WILDCARD = "<*>"
_HAS_DIGIT = re.compile(r"\d")
_GROUPS_KEY = "\x00groups"  # sentinel leaf key that cannot collide with a real token


@dataclass
class Template:
    template_id: str
    tokens: list[str]
    count: int = 0

    @property
    def template_str(self) -> str:
        return " ".join(self.tokens)


@dataclass
class DrainMiner:
    sim_threshold: float = 0.4
    max_depth: int = 4
    max_children: int = 100
    templates: dict[str, Template] = field(default_factory=dict)
    _root: dict = field(default_factory=dict, repr=False)
    _counter: int = field(default=0, repr=False)

    # ----------------------------------------------------------------- tree helpers

    @property
    def _prefix_len(self) -> int:
        """Number of leading-token layers (paper depth counts the root and leaf too)."""
        return max(1, self.max_depth - 2)

    @staticmethod
    def _token_key(token: str) -> str:
        """Tree routing key: any token containing a digit collapses to the wildcard branch."""
        return WILDCARD if _HAS_DIGIT.search(token) else token

    def _descend(self, tokens: list[str]) -> list[Template]:
        """Walk/extend the tree to the leaf group list for ``tokens``."""
        node = self._root.setdefault(len(tokens), {})
        for i in range(min(self._prefix_len, len(tokens))):
            key = self._token_key(tokens[i])
            if key != WILDCARD and key not in node:
                # Cap fan-out: overflow concrete tokens share the wildcard branch.
                concrete = sum(1 for k in node if k not in (WILDCARD, _GROUPS_KEY))
                if concrete >= self.max_children:
                    key = WILDCARD
            node = node.setdefault(key, {})
        return node.setdefault(_GROUPS_KEY, [])

    # ----------------------------------------------------------------- similarity

    @staticmethod
    def _seq_sim(template_tokens: list[str], tokens: list[str]) -> float:
        """Drain ``simSeq``: matching fraction, counting wildcard template positions as matches."""
        n = len(tokens)
        if n == 0:
            return 1.0
        matches = sum(1 for a, b in zip(template_tokens, tokens) if a == b or a == WILDCARD)
        return matches / n

    # ----------------------------------------------------------------- public API

    def add_log_line(self, line: str) -> Template:
        """Match ``line`` to an existing template or create a new one; return the template.

        The returned ``Template`` is the live, mutable group object: its ``tokens`` may gain wildcards as
        later lines are absorbed. Extract per-line parameters against the FINAL template after mining via
        :meth:`extract_params`.
        """
        tokens = line.split()
        groups = self._descend(tokens)

        best: Template | None = None
        best_sim = -1.0
        for tpl in groups:
            sim = self._seq_sim(tpl.tokens, tokens)
            if sim > best_sim:
                best_sim, best = sim, tpl

        if best is not None and best_sim >= self.sim_threshold:
            for i, (a, b) in enumerate(zip(best.tokens, tokens)):
                if a != b and a != WILDCARD:
                    best.tokens[i] = WILDCARD
            best.count += 1
            return best

        self._counter += 1
        tpl = Template(template_id=f"E{self._counter}", tokens=list(tokens), count=1)
        groups.append(tpl)
        self.templates[tpl.template_id] = tpl
        return tpl

    def mine(self, lines) -> dict[str, Template]:
        """Feed every line through the miner and return the final id -> template map."""
        for line in lines:
            self.add_log_line(line)
        return self.templates

    @staticmethod
    def extract_params(template: Template, line: str) -> list[str]:
        """Tokens of ``line`` at the FINAL template's wildcard positions (the variable parts)."""
        tokens = line.split()
        if len(tokens) != len(template.tokens):
            return []
        return [tok for tok, t in zip(tokens, template.tokens) if t == WILDCARD]
