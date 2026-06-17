"""Eval runners. Results are versioned under ``eval/results/`` so regressions are visible across commits.

The implementation lives in the installed package (``sift.evaluation``) so it imports cleanly from both
the ``sift`` CLI and here; this module re-exports the blueprint-named runners and adds a standalone entry
point (``python eval/runners.py --db sift.duckdb --labels data/anomaly_label.csv``).
"""

from __future__ import annotations

import argparse
import json

from sift.evaluation import (  # noqa: F401  (re-exported for the blueprint's API surface)
    load_labels,
    run_anomaly_metrics,
    run_groundedness,
    run_template_coverage,
    save_results,
)
from sift.store.schema import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sift eval runners")
    parser.add_argument("--db", default="sift.duckdb")
    parser.add_argument("--labels", required=True, help="path to anomaly_label.csv")
    args = parser.parse_args(argv)

    con = connect(args.db)
    try:
        results = {
            "template_coverage": run_template_coverage(con),
            "anomaly_metrics": run_anomaly_metrics(con, args.labels),
        }
    finally:
        con.close()
    path = save_results(results)
    print(json.dumps(results, indent=2))
    print(f"saved -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
