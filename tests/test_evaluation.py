"""Tests for the eval harness: template coverage and the anomaly confusion matrix / metrics."""

from __future__ import annotations

from sift.evaluation import run_anomaly_metrics, run_template_coverage, save_results
from sift.store.schema import connect


def test_template_coverage_is_full_on_clean_input(make_store, clean_lines):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        cov = run_template_coverage(con)
        assert cov["lines_read"] == len(clean_lines)
        assert cov["coverage"] == 1.0
    finally:
        con.close()


def test_anomaly_metrics_confusion_matrix(make_store, clean_lines, clean_labels):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        m = run_anomaly_metrics(con, clean_labels, rare_entity_share=0.3)
        # predicted {blk_3, blk_4, blk_5}; truth anomalous {blk_4, blk_5}
        assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 0, 2)
        assert m["recall"] == 1.0
        # metrics are rounded to 6 dp, so compare within that tolerance
        assert abs(m["precision"] - 2 / 3) < 1e-6
        assert abs(m["f1"] - 0.8) < 1e-6
        assert m["blocks_evaluated"] == 5
        assert m["labeled_anomalous"] == 2
    finally:
        con.close()


def test_save_results_writes_json(tmp_path, make_store, clean_lines, clean_labels):
    db_path, _ = make_store(clean_lines)
    con = connect(db_path)
    try:
        results = {"anomaly_metrics": run_anomaly_metrics(con, clean_labels, rare_entity_share=0.3)}
    finally:
        con.close()
    out = save_results(results, out_dir=str(tmp_path / "results"), stamp=123)
    assert out.endswith("eval-123.json")
    assert (tmp_path / "results" / "latest.json").exists()
