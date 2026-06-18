"""HDFS (Loghub) format adapter.

HDFS lines look like::

    081109 203518 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_-1608 src: /10.. dest: /10..
    \\____/ \\____/ \\_/ \\__/ \\__________________/  \\_________________ content _________________/
     date    time  pid level      component

* ``date``/``time`` are ``YYMMDD``/``HHMMSS`` (the dataset is from 2008), parsed to a real timestamp.
* ``content`` (everything after ``component:``) is what the miner templatizes.
* ``entity_id`` is the first ``blk_<digits>`` block id in the line — the HDFS anomaly ground truth is
  labeled per block, so this is the correlation key the eval groups on.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Iterator

_LINE = re.compile(
    r"^(?P<date>\d{6})\s+(?P<time>\d{6})\s+(?P<pid>\d+)\s+(?P<level>[A-Z]+)\s+"
    r"(?P<component>\S+?):\s+(?P<content>.*)$"
)
_BLOCK = re.compile(r"blk_-?\d+")


class HDFSAdapter:
    source_name = "HDFS.log"

    def parse(self, path: str) -> Iterator[dict]:
        """Yield one normalized record per non-empty line in the file."""
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                yield self.parse_line(line)

    def parse_line(self, line: str) -> dict:
        """Parse one raw line into a normalized record. Unparseable lines yield a minimal record
        with ``content == raw`` and ``ts is None`` so coverage accounting can see the miss."""
        m = _LINE.match(line)
        if not m:
            block = _BLOCK.search(line)
            return {
                "ts": None,
                "raw": line,
                "content": line,
                "source": self.source_name,
                "level": None,
                "entity_id": block.group(0) if block else None,
                "parsed": False,
            }
        content = m.group("content")
        block = _BLOCK.search(content)
        return {
            "ts": self._parse_ts(m.group("date"), m.group("time")),
            "raw": line,
            "content": content,
            "source": self.source_name,
            "level": m.group("level").upper(),
            "entity_id": block.group(0) if block else None,
            "parsed": True,
        }

    @staticmethod
    def _parse_ts(date: str, time: str) -> datetime | None:
        try:
            return datetime.strptime(date + time, "%y%m%d%H%M%S")
        except ValueError:
            return None
