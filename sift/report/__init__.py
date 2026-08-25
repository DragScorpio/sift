"""Render a markdown incident report from the AI layer's structured output."""

from __future__ import annotations

from typing import Any


def render_report(summary: dict, context: dict[str, Any] | None = None) -> str:
    """Render a clean markdown incident report.

    ``summary`` is the AI layer's structured object ({summary, hypotheses}). ``context`` (optional)
    carries the surrounding facts the report shows alongside it: ``evidence`` (stats + signals),
    ``groundedness``, and ``meta`` (provider/model/source).
    """
    context = context or {}
    evidence = context.get("evidence", {})
    stats = evidence.get("stats", {})
    meta = context.get("meta", {})
    grounded = context.get("groundedness", {})

    lines: list[str] = ["# Incident report", ""]

    source = meta.get("source")
    provider = meta.get("provider")
    model = meta.get("model")
    byline = []
    if source:
        byline.append(f"source `{source}`")
    if provider:
        byline.append(f"AI provider `{provider}`" + (f" ({model})" if model else ""))
    if byline:
        lines += ["_" + " · ".join(byline) + "_", ""]

    lines += ["## Summary", "", summary.get("summary", "_(none)_"), ""]

    if stats:
        lines += ["## Incident at a glance", ""]
        rows = [
            ("Events", stats.get("events")),
            ("Templates mined", stats.get("templates")),
            ("Blocks", stats.get("blocks")),
            ("Blocks predicted anomalous", stats.get("predicted_anomalous_blocks")),
            ("Time range", f"{stats.get('time_start')} → {stats.get('time_end')}"),
        ]
        lines += ["| Metric | Value |", "| --- | --- |"]
        lines += [f"| {k} | {v} |" for k, v in rows]
        lines += [""]

    hyps = summary.get("hypotheses", []) or []
    if hyps:
        lines += ["## Ranked root-cause hypotheses", ""]
        for i, h in enumerate(hyps, start=1):
            conf = h.get("confidence")
            conf_str = f"{conf:.2f}" if isinstance(conf, (int, float)) else "n/a"
            lines += [
                f"### {i}. {h.get('cause', '_(unspecified)_')}",
                "",
                f"- Confidence: {conf_str}",
            ]
            ev = h.get("evidence_event_ids") or []
            tpl = h.get("evidence_template_ids") or []
            if tpl:
                lines += [f"- Templates: {', '.join(map(str, tpl))}"]
            if ev:
                shown = ", ".join(str(e) for e in ev[:10])
                more = f" (+{len(ev) - 10} more)" if len(ev) > 10 else ""
                lines += [f"- Evidence events: {shown}{more}"]
            lines += [""]

    rares = evidence.get("rare_templates", [])
    if rares:
        lines += [
            "## Top rare templates (signal a)",
            "",
            "| Template | Blocks | Share | Example events |",
            "| --- | --- | --- | --- |",
        ]
        for r in rares[:10]:
            ev = ", ".join(str(e) for e in (r.get("event_ids") or [])[:3])
            tmpl = (r.get("template") or "").replace("|", "\\|")
            lines += [
                f"| `{r.get('template_id')}` {tmpl} | {r.get('entity_count')} "
                f"| {r.get('entity_share', 0) * 100:.2f}% | {ev} |"
            ]
        lines += [""]

    spikes = evidence.get("error_rate_spikes", [])
    if spikes:
        lines += [
            "## Error-rate spikes (signal b)",
            "",
            "| Window start | Errors | Total | Rate | Example events |",
            "| --- | --- | --- | --- | --- |",
        ]
        for s in spikes[:10]:
            ev = ", ".join(str(e) for e in (s.get("event_ids") or [])[:3])
            lines += [
                f"| {s.get('window_start')} | {s.get('errors')} | {s.get('total')} "
                f"| {s.get('error_rate', 0) * 100:.2f}% | {ev} |"
            ]
        lines += [""]

    devs = evidence.get("baseline_deviations", [])
    if devs:
        lines += [
            "## Baseline deviations (signal c)",
            "",
            "| Entity | JSD | Templates | Example events |",
            "| --- | --- | --- | --- |",
        ]
        for d in devs[:10]:
            ev = ", ".join(str(e) for e in (d.get("event_ids") or [])[:3])
            tpls = ", ".join(d.get("template_ids") or [])
            lines += [f"| {d.get('entity_id')} | {d.get('jsd', 0):.4f} | {tpls} | {ev} |"]
        lines += [""]

    clusters = evidence.get("incident_clusters", [])
    if clusters:
        lines += [
            "## Incident clusters",
            "",
            "| Cluster | Entities | Templates | Score | Time range |",
            "| --- | --- | --- | --- | --- |",
        ]
        for c in clusters[:10]:
            ents = len(c.get("entity_ids", []))
            tpls = len(c.get("template_ids", []))
            ts = c.get("time_start", "")
            te = c.get("time_end", "")
            tr = f"{ts} - {te}" if ts else ""
            lines += [
                f"| {c.get('cluster_id')} | {ents} | {tpls} | {c.get('score', 0):.4f} | {tr} |"
            ]
        lines += [""]

    if grounded:
        frac = grounded.get("grounded_fraction", 1.0)
        lines += [
            "## Groundedness",
            "",
            f"- Cited ids: {grounded.get('total_citations', 0)} "
            f"({grounded.get('event_ids_cited', 0)} events, "
            f"{grounded.get('template_ids_cited', 0)} templates)",
            f"- Grounded fraction: {frac * 100:.1f}% "
            "(share of cited ids that exist in the store)",
        ]
        bad_e = grounded.get("invalid_event_ids") or []
        bad_t = grounded.get("invalid_template_ids") or []
        if bad_e or bad_t:
            lines += [f"- ⚠️ Hallucinated ids: events {bad_e}, templates {bad_t}"]
        lines += [""]

    return "\n".join(lines).rstrip() + "\n"
