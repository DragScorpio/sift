"""Own implementation of the Drain log template miner.

Drain builds a fixed-depth parse tree keyed on log length and leading tokens, then matches each line to a
log group by token similarity, creating a new template when similarity drops below a threshold.

This is the centerpiece "I built software, not a prompt" proof, so it is implemented from scratch.
``drain3`` is permitted ONLY as a comparison baseline in the eval, never as the shipped miner.

Worker: implement the tree and matching. Template ids must be stable across runs on the same input.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Template:
    template_id: str
    tokens: list[str]
    count: int = 0


@dataclass
class DrainMiner:
    sim_threshold: float = 0.4
    max_depth: int = 4
    templates: dict[str, Template] = field(default_factory=dict)

    def add_log_line(self, line: str) -> Template:
        """Match ``line`` to an existing template or create a new one; return the template."""
        raise NotImplementedError

    def mine(self, lines) -> dict[str, Template]:
        for line in lines:
            self.add_log_line(line)
        return self.templates
