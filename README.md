# Sift — Incident Investigator

A mini-Splunk-plus-AI-SRE. Sift ingests public log datasets, mines them into structured event templates,
detects and correlates anomalies, then has an **evaluated** AI layer propose evidence-grounded root-cause
hypotheses and draft a short incident report.

The defensible value is the log-intelligence engine — a from-scratch Drain template miner, a DuckDB event
store, and anomaly signals scored against ground-truth labels. The AI is one grounded, measured component
on top, not the product.

> **Status: v0.2 shipped.** Runs end-to-end on the public Loghub HDFS benchmark with quantitative results
> (below). See the [Roadmap](#roadmap) below for v0.3.

## Why it's not a prompt wrapper

Remove the LLM and there is still a real system: a log template miner (Drain, implemented from scratch), a
columnar event store, two anomaly signals, and a quantitative eval harness that scores results against
ground-truth labels. The AI portion is **grounded** (every claim cites real event ids) and **evaluated**
(a deterministic groundedness check that is unit-tested to catch hallucinated ids), never an untested
prompt. The LLM sits behind a provider-agnostic interface, so anyone with any model — or no model at all —
can run it.

## Results on Loghub HDFS (v0.1)

A real run over a 10,000-block slice of the [Loghub HDFS_v1](https://github.com/logpai/loghub) benchmark
(252,433 log lines, 423 blocks labeled anomalous). Numbers are reproducible with the commands below and
versioned in [`eval/results/latest.json`](eval/results/latest.json).

| Stage | Metric | Result |
|-------|--------|--------|
| Template mining | Coverage (lines parsed → template) | **100.0%** |
| Template mining | Distinct templates mined | **29** (Loghub's published reference: 29) |
| Anomaly detection | Precision / Recall / **F1** | 0.980 / 0.797 / **0.879** |
| Anomaly detection | Confusion (TP/FP/FN/TN) | 337 / 7 / 86 / 9570 |
| AI groundedness | Cited ids that exist in the store | **100%** |

The own Drain miner independently arrives at **29 templates** — the same count Loghub publishes for HDFS —
a good external sanity check that the from-scratch implementation is sound.

The anomaly detector is unsupervised: a block is flagged if it contains an event type seen in ≤5% of
blocks. That single, label-free rule gets **F1 0.879** against the labels. The threshold is not tuned to
the labels — the eval reports a sweep to prove it:

| rare-template share | predicted | precision | recall | F1 |
|--------------------:|----------:|----------:|-------:|------:|
| 0.5% | 40 | 0.925 | 0.087 | 0.160 |
| 1% | 202 | 0.965 | 0.461 | 0.624 |
| 2% | 344 | 0.980 | 0.797 | 0.879 |
| 5% (default) | 344 | 0.980 | 0.797 | **0.879** |

> **A finding the eval surfaced.** HDFS logs WARN heavily (~12% of lines) on normal blocks, so the original
> "flag any block with a WARN/ERROR event" rule flagged ~94% of blocks (precision ~3%). Block prediction
> therefore uses rare templates only; the error-rate spike stays a *temporal* signal in the report (it
> correctly pinpoints the 22:00 incident burst). This is exactly what an eval harness is for.

## What it looks like

`sift analyze` mines the log into event templates, flags the rare-template anomalies (signal a) and
error-rate spikes (signal b) with their supporting event ids, then emits a grounded AI incident report:

![sift analyze — anomaly signals with supporting event ids](docs/images/01-analyze-1.png)

![sift analyze — grounded incident report: ranked hypotheses citing real event and template ids](docs/images/01-analyze-2.png)

`sift eval` scores the whole pipeline against ground-truth labels — template coverage, anomaly
precision / recall / F1, a threshold sweep, and AI groundedness:

![sift eval — coverage, precision/recall/F1, threshold sweep, groundedness](docs/images/02-eval.png)

All 26 unit tests green (miner, adapter, store, anomaly, eval, groundedness):

![pytest — 26 passed](docs/images/03-tests.png)

## Quickstart

```bash
uv venv && uv pip install -e ".[dev,anthropic]"   # or: python -m venv .venv && pip install -e ".[dev]"
python eval/datasets/download_hdfs.py             # fetch Loghub HDFS + build a labeled slice (gitignored)
sift ingest data/HDFS_slice.log                   # mine templates -> DuckDB
sift analyze                                       # anomaly signals + grounded AI incident report
sift eval --labels data/anomaly_label.slice.csv    # coverage + precision/recall + groundedness
```

```bash
pytest          # 26 tests, all green
```

### Choosing a model

The LLM is behind a provider-agnostic `LLMClient.complete(messages, schema) -> dict` protocol with
adapters selected by `SIFT_LLM_PROVIDER`:

- `anthropic` (default when `ANTHROPIC_API_KEY` is set) — structured output via a forced tool call.
- `openai` (when `OPENAI_API_KEY` is set) — structured output via the `json_schema` response format.
- `offline` (default with no key) — a deterministic, no-network client that reads the same structured
  evidence and emits a grounded summary. It is a baseline/test double, not a fake provider; the
  groundedness eval is provider-agnostic, so it scores whatever model you plug in.

The numbers above were produced with the offline client (no key in the build environment). The
groundedness check has teeth regardless: a unit test feeds it a summary citing fabricated ids and asserts
the score drops and the offending ids are reported.

## How it works

1. **Ingestion** (`sift/ingest`) — pluggable per-format adapters parse raw lines into normalized records
   (timestamp, severity, the block id used as a correlation key, and the message body to templatize).
2. **Template mining** (`sift/mining/drain.py`) — an **own** implementation of the Drain algorithm: a
   fixed-depth parse tree keyed on log length and leading tokens, with token-similarity matching at the
   leaves. Template ids are stable across runs on the same input. `drain3` is allowed only as a future
   eval baseline, never as the shipped miner.
3. **Store** (`sift/store`) — DuckDB columnar `events` + `templates` tables; bulk-loaded via `COPY`
   (≈250k rows/second) so analytical queries back every engine above.
4. **Anomaly engine** (`sift/anomaly`) — three signals: (a) rare/never-before-seen templates,
   (b) error-rate spikes in sliding time windows, and (c) baseline-deviation blocks (JSD of a block's
   template mix vs the global baseline). Each returns scored anomalies with supporting event ids.
5. **Correlation** (`sift/correlate`) — groups co-occurring anomalies into incident clusters by entity
   overlap and temporal proximity (union-find over shared blocks and adjacent time windows).
6. **AI layer** (`sift/ai`) — turns the anomaly evidence into a strict JSON object (ranked hypotheses,
   each citing real event/template ids), optionally calling read-only tools over the store in a
   multi-turn loop, then runs a deterministic groundedness check.
7. **Report** (`sift/report`) — renders a clean markdown incident report from the structured output.

For the engineering rationale behind these choices (own Drain, the anomaly approach and what the eval
changed, the DuckDB `COPY` decision, the provider-agnostic AI), see [`docs/DESIGN.md`](docs/DESIGN.md).

## Layout

```
sift/        ingest · mining (own Drain) · store (DuckDB) · anomaly · correlate · ai · report · evaluation
eval/        dataset download/slice script · runners · versioned results (latest.json)
tests/       40 unit tests (miner, adapter, store, anomaly, correlation, tools, eval, groundedness, judge)
data/        gitignored; see data/README.md for the dataset + license
```

## Roadmap

- **v0.1** — own Drain miner, HDFS adapter, DuckDB store, rare-template + error-rate-spike signals,
  provider-agnostic AI with groundedness check, eval harness. 26 tests.
- **v0.2** (current) — baseline-deviation signal (JSD), anomaly correlation into incident clusters,
  read-only AI tool calls over the store, LLM-as-judge hypothesis scoring, `drain3` baseline comparison.
  40 tests.
- **v0.3** — FastAPI backend + a minimal React timeline/anomaly explorer, and a second dataset adapter
  (BGL or Linux) to exercise the format-adapter abstraction.

## License

MIT. Uses only public, unrestricted libraries and public research datasets (Loghub HDFS; cite
[logpai/loghub](https://github.com/logpai/loghub)).
