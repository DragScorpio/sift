"""Log format adapter protocol. One adapter per dataset/format keeps ingestion pluggable.

A normalized record is a plain dict so adapters stay dependency-free:

    {
      "ts":        datetime | None,   # parsed event time
      "raw":       str,               # the original line (kept verbatim for the report/evidence)
      "content":   str,               # the message body the miner templatizes (header stripped)
      "source":    str,               # logical source, e.g. the file name
      "level":     str | None,        # severity, upper-cased (INFO/WARN/ERROR/...)
      "entity_id": str | None,        # correlation key (HDFS: the blk_* id); None if the line has none
    }

Only ``raw`` and ``content`` are strictly required; the rest may be ``None`` when a format lacks them.
"""

from __future__ import annotations

from typing import Iterator, Protocol


class FormatAdapter(Protocol):
    def parse(self, path: str) -> Iterator[dict]:
        """Yield normalized records (see module docstring) — one per log line."""
        ...
