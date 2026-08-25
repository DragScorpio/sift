# Sift — Design Notes

This document explains *why* Sift is built the way it is. For *what* it does and how to run it, see the
[README](../README.md).

## Goal

Turn a raw log stream into structured events, a ranked list of anomalies, and a grounded, machine-checked
incident summary. The design constraint that shapes everything: the log-intelligence engine must stand on
its own (remove the LLM and there is still real software), and the AI component must be **measured**, not
assumed to work.

## Pipeline

```
raw log ──▶ ingest (parse) ──▶ mine (Drain) ──▶ DuckDB store ──▶ anomaly signals ──▶ AI summary ──▶ report
            sift/ingest        sift/mining      sift/store       sift/anomaly        sift/ai        sift/report
                                                                                          │
                                                                          eval: coverage · P/R/F1 · groundedness
                                                                                     sift/evaluation
```

Each stage has one job and a narrow interface, so a stage can be swapped without touching the others (a new
log format is a new ingest adapter; a new model is a new LLM adapter).

## Key decisions

### 1. Own Drain miner, not a dependency

Template mining is the centerpiece, so it is implemented from scratch (`sift/mining/drain.py`) rather than
pulling in `drain3`. The point of the project is to demonstrate building the algorithm, not importing it.
`drain3` is reserved as a *comparison baseline* in a future eval, never as the shipped miner. A good
external check that the implementation is sound: on the HDFS benchmark it independently arrives at **29
templates**, the same count Loghub publishes.

### 2. Block-level correlation key in the schema

HDFS ground truth is labeled per *block* (`blk_*`), so the store carries a generic `entity_id` column (the
adapter's correlation key; the block id for HDFS, a request/trace id for other formats). The anomaly eval
groups on it, so it earns a column rather than living inside the `params` JSON. `level` (severity) is a
column for the same reason — signal (b) needs it, and nearly every log format has a severity. These are
deliberately generic so other adapters reuse them.

### 3. Anomaly detection: rarity of event *type*, not volume

The block-level signal is unsupervised: a block is flagged if it contains an event *type* that appears in
≤ `rare_entity_share` of all blocks (default 5%). The reasoning: normal HDFS blocks all follow the same
lifecycle, so an event type seen in only a sliver of blocks is, by construction, off the happy path (an
exception, a redundant request, an unexpected error). Rarity-of-type is a label-free proxy for "abnormal."

The threshold is a first-principles default, **not** tuned to the labels. The eval reports a sweep across
thresholds to make that auditable.

### 4. The eval drove a real design change

An honest eval is supposed to change the design, and it did. The first block rule was "rare template **OR**
any error-level event." But HDFS logs WARN heavily (~12% of lines) on perfectly normal blocks, so OR-ing in
"any WARN/ERROR event" flagged ~94% of blocks and collapsed precision to ~3%. Block prediction was changed
to **rare-templates-only** (precision ~0.98, recall ~0.80, F1 ~0.88). The error-rate spike remains a
*temporal* signal surfaced in the report (it correctly pinpoints the incident burst), just not a block
flag. Severity can be opted back in per dataset for formats where it is block-meaningful.

### 5. DuckDB bulk load via `COPY`, no `PRIMARY KEY`

Ingestion buffers parsed events and bulk-loads them. The method matters a lot at scale:

| Method | ~250k rows |
|--------|-----------|
| `executemany` / chunked multi-row `VALUES` | > 80 s |
| same, with a `PRIMARY KEY` (ART index per row) | ~175 s for *50k* |
| stage a temp CSV + `COPY` (parallel C++ reader) | ~1 s |

So events are staged to a temporary CSV and `COPY`'d in, and the big tables carry **no** `PRIMARY KEY`
(uniqueness is guaranteed by construction — `event_id` is a running counter, `template_id` is unique by
mining — and DuckDB's columnar scans serve the group-by/filter queries without an index). End-to-end
ingest dropped from minutes to ~9 s.

### 6. Provider-agnostic LLM, with an offline client

The rest of the system depends only on `LLMClient.complete(messages, schema) -> dict`
(`sift/ai/llm.py`). Vendor SDKs are imported *only* inside their adapter, so swapping providers never
touches the engine. A deterministic `OfflineClient` implements the same protocol with no network: it reads
the same structured evidence and emits a grounded, schema-shaped object. It is a baseline / test double,
not a fake provider — when an API key is present the eval scores a real model instead.

### 7. Groundedness is enforced, not hoped for

The AI must cite real evidence. After the model returns its structured object, `check_groundedness`
(`sift/ai/summarize.py`) verifies every cited event/template id actually exists in the store and reports the
offending ids if not. This is deterministic (a database lookup, no second model) and is unit-tested by
feeding it fabricated ids and asserting the score drops — so the check provably has teeth.

## Data model

```
templates(template_id, template, first_seen_ts, count)
events(event_id, ts, template_id, params, raw, source, entity_id, level)
ingest_meta(key, value)   -- ingest stats so coverage is measured over lines actually read
```

`params` is a JSON array of the variable tokens extracted at each template's wildcard positions. See
`sift/store/schema.py` for the full rationale on each column.

## Eval methodology

Three independent measurements, only one of which touches the AI:

- **Template coverage** — fraction of read lines parsed to a template (engine only; no AI, no labels).
- **Anomaly precision/recall/F1** — the deterministic block predictions vs. the human ground-truth labels
  (`anomaly_label.csv`). This grades the *engine*, not the AI.
- **Groundedness** — fraction of the AI's cited ids that exist in the store (deterministic; grades the AI's
  honesty, not a second model).

Results are written to `eval/results/latest.json` so they are versioned and regressions show up in diffs.

## Known limitations / roadmap

- v0.1 is **batch**, not streaming. A continuous-ingest deployment would need bounded queues, backpressure,
  and an event-retention policy; none of that is present because the input is a finite dataset.
- The block rule uses presence of a rare type, not *how much* a block's event mix deviates. The
  baseline-deviation signal (v0.2) is the rigorous version of that idea.
- Hypotheses are single-shot. v0.2 adds read-only tool calls over the store and LLM-as-judge scoring of
  hypothesis quality, plus a `drain3` baseline comparison for the miner.

## v0.2 additions

### 8. Baseline deviation (signal c)

The v0.1 rare-template signal is binary: a block either contains a rare type or it doesn't. Baseline
deviation is the continuous version: how much does a block's template mix differ from the average?

For each block, build a template-frequency distribution (what fraction of the block's events fall into each
template). Compute the same distribution averaged across all blocks (the "baseline"). Measure
Jensen-Shannon divergence (JSD) between the two. JSD is bounded [0, ln(2)], symmetric, and well-defined
for distributions with zeros. Blocks whose JSD exceeds mean + k*std are flagged.

This catches blocks that are anomalous not because they contain a rare *type*, but because their *mix* of
even common types is unusual (e.g., a block with ten times the normal ratio of one event type).

### 9. Correlation engine

Anomaly signals fire independently; the correlation engine groups them into incident clusters. Two anomalies
merge into one cluster if they share an entity (block) or their supporting events fall within a configurable
time window. The algorithm is union-find: each anomaly is a node, entity overlap and temporal proximity
create edges, and connected components become clusters. Each cluster carries a score (the max of its
constituent anomaly scores), the set of involved entities and templates, and a time range.

### 10. AI tool calls

The AI layer can now call read-only tools over the event store in a multi-turn loop before producing its
final summary. Tools: `count_template` (event count for a template, optionally in a time range),
`compare_rates` (before/after a pivot timestamp), `get_events` (sample events for an entity),
`sample_template_events` (sample event ids for a template). The Anthropic adapter does real multi-turn
tool use; the OfflineClient skips tools and works from the enriched evidence.

### 11. LLM-as-judge

Hypothesis quality is now scored, not just assumed. Three axes (1-5 each): relevance (does the hypothesis
address a real failure mode?), groundedness (does it cite real evidence?), and specificity (is it
actionable?). For the offline client, a deterministic judge matches hypothesis text against known HDFS
failure modes. For real models, the same LLM is asked to score its own hypotheses against a rubric. The
result is an aggregate quality score in [0, 1] reported alongside the other eval metrics.

### 12. drain3 baseline comparison

The eval now optionally runs `drain3` (the reference open-source Drain implementation) on the same input
and compares: template count, exact template overlap, and templates unique to each miner. This is the
"calibration against an established baseline" the blueprint called for. `drain3` is an optional
dependency; the comparison degrades gracefully to a stub if it is not installed.
