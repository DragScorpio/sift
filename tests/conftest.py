"""Shared pytest fixtures. All test data is synthetic HDFS-format text (format examples, not labels)."""

from __future__ import annotations

import pytest

from sift.ingest import ingest_file

# Five blocks. blk_1/2 normal; blk_3 normal but carries a rare template (a false-positive probe);
# blk_4 anomalous via an ERROR-level exception; blk_5 anomalous via a rare INFO template.
CLEAN_LINES = [
    "081109 203518 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_1 src: /10.0.0.1:1 dest: /10.0.0.1:2",
    "081109 203519 145 INFO dfs.DataNode$PacketResponder: PacketResponder 1 for block blk_1 terminating",
    "081109 203520 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_2 src: /10.0.0.3:1 dest: /10.0.0.3:2",
    "081109 203521 145 INFO dfs.DataNode$PacketResponder: PacketResponder 2 for block blk_2 terminating",
    "081109 203522 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_3 src: /10.0.0.5:1 dest: /10.0.0.5:2",
    "081109 203523 145 INFO dfs.DataNode$PacketResponder: PacketResponder 1 for block blk_3 terminating",
    "081109 203524 145 INFO dfs.DataNode: Reopen Block blk_3",
    "081109 203525 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_4 src: /10.0.0.7:1 dest: /10.0.0.7:2",
    "081109 203526 145 INFO dfs.DataNode$PacketResponder: PacketResponder 1 for block blk_4 terminating",
    "081109 203527 145 ERROR dfs.DataNode$DataXceiver: Got exception while serving block blk_4 to /10.0.0.7",
    "081109 203528 143 INFO dfs.DataNode$DataXceiver: Receiving block blk_5 src: /10.0.0.9:1 dest: /10.0.0.9:2",
    "081109 203529 145 INFO dfs.DataNode$PacketResponder: PacketResponder 1 for block blk_5 terminating",
    "081109 203530 145 INFO dfs.FSNamesystem: PendingReplicationMonitor timed out block blk_5",
]

# Three one-minute windows; only the last carries an ERROR, so its error fraction spikes.
SPIKE_LINES = [
    "081109 203501 1 INFO dfs.X: Receiving block blk_a src: a dest: b",
    "081109 203502 1 INFO dfs.X: Receiving block blk_a src: a dest: b",
    "081109 203601 1 INFO dfs.X: Receiving block blk_b src: a dest: b",
    "081109 203602 1 INFO dfs.X: Receiving block blk_b src: a dest: b",
    "081109 203701 1 INFO dfs.X: Receiving block blk_c src: a dest: b",
    "081109 203702 1 ERROR dfs.X: Got exception serving block blk_c",
]


@pytest.fixture
def clean_lines() -> list[str]:
    return list(CLEAN_LINES)


@pytest.fixture
def spike_lines() -> list[str]:
    return list(SPIKE_LINES)


@pytest.fixture
def make_store(tmp_path):
    """Factory: write ``lines`` to a temp log, ingest, and return ``(db_path, stats)``."""

    def _make(lines, name="t", **kwargs):
        log = tmp_path / f"{name}.log"
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        db_path = tmp_path / f"{name}.duckdb"
        stats = ingest_file(str(log), db_path=str(db_path), **kwargs)
        return str(db_path), stats

    return _make


@pytest.fixture
def clean_labels(tmp_path):
    """Ground-truth labels matching CLEAN_LINES: blk_4 and blk_5 anomalous."""
    path = tmp_path / "labels.csv"
    path.write_text(
        "BlockId,Label\n"
        "blk_1,Normal\nblk_2,Normal\nblk_3,Normal\nblk_4,Anomaly\nblk_5,Anomaly\n",
        encoding="utf-8",
    )
    return str(path)
