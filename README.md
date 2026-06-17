# Sift — Incident Investigator

A mini-Splunk-plus-AI-SRE. Sift ingests public log datasets, mines them into structured event templates,
detects and correlates anomalies, then has an **evaluated** AI layer propose ranked, evidence-grounded
root-cause hypotheses and draft a short incident report.

The defensible value is the log-intelligence engine (template mining, a DuckDB event store, anomaly and
correlation engines). The AI is one grounded, measured component on top, not the product.

> Status: scaffolded skeleton. Implementation in progress. See
> [`../blueprints/01-sift.md`](../blueprints/01-sift.md) for the full spec, milestones, and acceptance
> criteria, and [`../PORTFOLIO.md`](../PORTFOLIO.md) for the initiative rules.

## Why it's not a prompt wrapper

Remove the LLM and there is still a real system: a log template miner (Drain, implemented from scratch),
a columnar event store, three anomaly signals, a correlation engine, and a quantitative eval harness that
scores results against ground-truth labels. The AI portion is grounded (every claim cites real event ids)
and evaluated, never an untested prompt.

## Quickstart (once implemented)

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev,anthropic]"
python eval/datasets/download_hdfs.py              # fetches public Loghub HDFS data (not committed)
sift ingest data/HDFS.log
sift analyze
sift eval
```

Pick the model provider with `SIFT_LLM_PROVIDER=anthropic` (default) or `openai`, plus that provider's
API key in the environment. Any capable model works; the LLM is behind a provider-agnostic interface.

## Layout

```
sift/        ingest · mining (own Drain) · store (DuckDB) · anomaly · correlate · ai · report
eval/        dataset download scripts · runners · versioned results
tests/
data/        gitignored; see data/README.md
```

## License

MIT (intended). Uses only public, unrestricted libraries and public research datasets.
