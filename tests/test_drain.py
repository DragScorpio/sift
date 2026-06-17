"""Tests for the own Drain miner: grouping, stable ids, length separation, param extraction."""

from __future__ import annotations

from sift.mining.drain import WILDCARD, DrainMiner


def test_groups_similar_lines_into_one_template():
    lines = [
        "PacketResponder 1 for block blk_1 terminating",
        "PacketResponder 2 for block blk_2 terminating",
        "PacketResponder 1 for block blk_3 terminating",
    ]
    miner = DrainMiner()
    miner.mine(lines)
    assert len(miner.templates) == 1
    tpl = next(iter(miner.templates.values()))
    assert tpl.template_str == "PacketResponder <*> for block <*> terminating"
    assert tpl.count == 3


def test_template_ids_are_stable_across_runs():
    lines = [
        "Receiving block blk_1 src: /a dest: /b",
        "PacketResponder 1 for block blk_1 terminating",
        "Receiving block blk_2 src: /c dest: /d",
        "Deleting block blk_2 file /x/y",
    ]
    a = DrainMiner().mine(lines)
    b = DrainMiner().mine(lines)
    assert {tid: t.template_str for tid, t in a.items()} == {
        tid: t.template_str for tid, t in b.items()
    }


def test_different_lengths_get_different_templates():
    miner = DrainMiner()
    t1 = miner.add_log_line("alpha beta gamma delta")
    t2 = miner.add_log_line("alpha beta")
    assert t1.template_id != t2.template_id
    assert len(miner.templates) == 2


def test_extract_params_returns_variable_tokens():
    lines = [
        "PacketResponder 1 for block blk_1 terminating",
        "PacketResponder 2 for block blk_2 terminating",
    ]
    miner = DrainMiner()
    for ln in lines:
        miner.add_log_line(ln)
    tpl = next(iter(miner.templates.values()))
    assert WILDCARD in tpl.tokens
    assert DrainMiner.extract_params(tpl, lines[0]) == ["1", "blk_1"]


def test_single_line_has_no_wildcards_yet():
    miner = DrainMiner()
    tpl = miner.add_log_line("Reopen Block blk_42")
    assert tpl.template_str == "Reopen Block blk_42"
    assert DrainMiner.extract_params(tpl, "Reopen Block blk_42") == []
