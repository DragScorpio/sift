"""Log format adapter protocol. One adapter per dataset/format keeps ingestion pluggable."""

from __future__ import annotations

from typing import Iterator, Protocol


class FormatAdapter(Protocol):
    def parse(self, path: str) -> Iterator[dict]:
        """Yield normalized records: ``{"ts": ..., "raw": str, "source": str}`` per log line."""
        ...
