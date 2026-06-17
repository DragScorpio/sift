"""HDFS (Loghub) format adapter. Worker: implement ``parse`` for the HDFS log line format."""

from __future__ import annotations

from typing import Iterator


class HDFSAdapter:
    def parse(self, path: str) -> Iterator[dict]:
        raise NotImplementedError
