"""Reporting: facts -> JSON, Markdown, a self-contained HTML dashboard, and Power BI exports.

Every number on the page is read from the warehouse by `compute_facts`; the renderers only
format. If the run used synthetic data, the page says so in a banner that cannot be missed.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

import pandas as pd

from . import warehouse
from .validate import RULES

POWERBI_TABLES = [
    "dim_county",
    "dim_court",
    "dim_period",
    "fact_court_activity",
    "dq_findings",
    "analytics_pending_trend",
    "v_court_fy",
    "v_quarter_type",
]


def _pct(num: float, den: float) -> float:
    return round(100.0 * num / den, 1) if den else 0.0


def compute_facts(conn) -> dict:
    q = lambda sql, p=(): warehouse.query(conn, sql, p)  # noqa: E731
    run = q("SELECT * FROM etl_run").iloc[0].to_dict()
    periods = q("SELECT fiscal_year, COUNT(*) AS n FROM dim_period GROUP BY fiscal_year")
    full = periods[periods["n"] == 12]
    fy = int((full if not full.empty else periods)["fiscal_year"].max())
    n_periods = int(periods.loc[periods["fiscal_year"] == fy, "n"].iloc[0])

    scope = q(
        "SELECT COUNT(DISTINCT c.county_id) AS counties_reporting, COUNT(DISTINCT k.region) AS regions "
        "FROM staging_activity s JOIN dim_period p USING (period) JOIN dim_court c USING (court_id) "
        "JOIN dim_county k ON k.county_id = c.county_id WHERE p.fiscal_year = ?",
        (fy,),
    ).iloc[0]
    totals = q(
        "SELECT (SELECT COUNT(*) FROM dim_county) AS counties, (SELECT COUNT(*) FROM dim_court) AS courts"
    ).iloc[0]

    work = q(
        "SELECT SUM(filings) AS filings, SUM(dispositions) AS dispositions, COUNT(*) AS courts, "
        "SUM(CASE WHEN clearance_rate >= 0.9 THEN 1 ELSE 0 END) AS ge90 FROM v_court_fy WHERE fiscal_year = ?",
        (fy,),
    ).iloc[0]

    expected = q(
        "SELECT court_type, COUNT(*) * ? AS expected FROM dim_court GROUP BY court_type",
        (n_periods,),
    )
    received = q(
        "SELECT c.court_type, COUNT(DISTINCT s.court_id || '|' || s.period) AS received "
        "FROM staging_activity s JOIN dim_court c USING (court_id) JOIN dim_period p USING (period) "
        "WHERE p.fiscal_year = ? GROUP BY c.court_type",
        (fy,),
    )
    comp = expected.merge(received, on="court_type", how="left").fillna({"received": 0})
    compliance = [
        {
            "court_type": r.court_type,
            "expected": int(r.expected),
            "received": int(r.received),
            "pct": _pct(r.received, r.expected),
        }
        for r in comp.itertuples()
    ]

    by_rule = q(
        "SELECT rule_id, severity, COUNT(*) AS n FROM dq_findings GROUP BY rule_id, severity ORDER BY rule_id"
    )
    findings = [
        {
            "rule_id": r.rule_id,
            "name": RULES[r.rule_id].name if r.rule_id in RULES else r.rule_id,
            "severity": r.severity,
            "count": int(r.n),
        }
        for r in by_rule.itertuples()
    ]

    missing = q(
        "SELECT county_name, region, missing_court_months FROM v_county_missing_reports "
        "ORDER BY missing_court_months DESC, county_name LIMIT 10"
    )
    trend = q(
        "SELECT court_id, court_type, ROUND(first_pending, 0) AS first_pending, ROUND(last_pending, 0) AS last_pending, "
        "ROUND(rel_slope * 100, 2) AS growth_pct_per_month, ROUND(q_value, 4) AS q_value "
        "FROM analytics_pending_trend WHERE increasing = 1 ORDER BY rel_slope DESC LIMIT 10"
    )
    n_trend = int(q("SELECT SUM(increasing) AS n FROM analytics_pending_trend")["n"].iloc[0] or 0)
    n_tested = int(q("SELECT COUNT(*) AS n FROM analytics_pending_trend")["n"].iloc[0])
    anomalies = q(
        "SELECT rule_id, court_id, case_type, period, message FROM dq_findings "
        "WHERE rule_id IN ('DQ101', 'DQ102') ORDER BY period DESC, court_id LIMIT 10"
    )

    return {
        "run": {k: (v.item() if hasattr(v, "item") else v) for k, v in run.items()},
        "is_synthetic": "synthetic" in str(run["source_label"]).lower(),
        "fiscal_year": fy,
        "scope": {
            "counties_reporting": int(scope["counties_reporting"]),
            "counties_total": int(totals["counties"]),
            "regions": int(scope["regions"]),
            "courts_total": int(totals["courts"]),
        },
        "workload": {
            "filings": int(work["filings"] or 0),
            "dispositions": int(work["dispositions"] or 0),
            "clearance_pct": _pct(work["dispositions"] or 0, work["filings"] or 0),
            "courts_with_activity": int(work["courts"] or 0),
            "courts_clearance_ge90": int(work["ge90"] or 0),
            "courts_clearance_ge90_pct": _pct(work["ge90"] or 0, work["courts"] or 0),
        },
        "compliance": compliance,
        "findings": findings,
        "top_missing_counties": missing.to_dict("records"),
        "backlog": {"flagged": n_trend, "tested": n_tested, "top": trend.to_dict("records")},
        "anomalies": anomalies.to_dict("records"),
    }


# ------------------------------------------------------------------------------ rendering
CSS = """
:root{--bg:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--blue:#257de0;
--good:#006c10;--crit:#b3261e;--warn-bg:#fff4d6;--warn-ink:#5c4400}
@media (prefers-color-scheme:dark){:root{--bg:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;
--grid:#303030;--blue:#338ced;--good:#0aac23;--crit:#eb6263;--warn-bg:#3a2f08;--warn-ink:#f6dc8a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1000px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}
.sub{color:var(--ink2);margin:0 0 16px}.banner{background:var(--warn-bg);color:var(--warn-ink);
padding:10px 14px;border-radius:8px;margin:12px 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}
.kpi{background:var(--surface);border:1px solid var(--grid);border-radius:10px;padding:12px 14px}
.kpi b{display:block;font-size:28px;line-height:1.2}.kpi span{color:var(--ink2);font-size:13px}
table{width:100%;border-collapse:collapse;background:var(--surface);border:1px solid var(--grid);border-radius:10px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--grid);font-size:14px}
th{color:var(--ink2);font-weight:600}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.bar{display:flex;align-items:center;gap:10px;margin:6px 0}.bar .lbl{width:210px;color:var(--ink2)}
.bar .track{flex:1;background:var(--grid);height:14px;border-radius:0 4px 4px 0}
.bar .fill{background:var(--blue);height:14px;border-radius:0 4px 4px 0}.bar .val{width:56px;text-align:right}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-weight:600;border:1px solid currentColor}
.pass{color:var(--good)}.fail{color:var(--crit)}
.note{color:var(--ink2);font-size:13px}code{background:var(--grid);padding:1px 5px;border-radius:4px}
"""


def _table(rows: list[dict], cols: list[tuple[str, str, bool]]) -> str:
    if not rows:
        return '<p class="note">None.</p>'
    head = "".join(
        f'<th class="{"n" if num else ""}">{escape(label)}</th>' for _, label, num in cols
    )
    body = ""
    for r in rows:
        body += (
            "<tr>"
            + "".join(
                f'<td class="{"n" if num else ""}">{escape(str(r[key]))}</td>'
                for key, _, num in cols
            )
            + "</tr>"
        )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_html(f: dict) -> str:
    run, sc, wl = f["run"], f["scope"], f["workload"]
    gate_ok = run["gate_status"] == "PASS"
    gate = (
        '<span class="badge pass">&#10003; Publication gate: PASS</span>'
        if gate_ok
        else '<span class="badge fail">&#10007; Publication gate: FAIL</span>'
    )
    banner = ""
    if f["is_synthetic"]:
        banner = (
            '<div class="banner"><b>Synthetic demonstration data.</b> These figures were generated to test '
            "the pipeline. They are not Texas court statistics and say nothing about any real court or county.</div>"
        )
    bars = "".join(
        f'<div class="bar"><span class="lbl">{escape(c["court_type"].replace("_", " "))}</span>'
        f'<span class="track"><span class="fill" style="display:block;width:{c["pct"]}%"></span></span>'
        f'<span class="val">{c["pct"]}%</span></div>'
        for c in f["compliance"]
    )
    kpis = [
        (f"{sc['counties_reporting']} / {sc['counties_total']}", "counties reporting"),
        (str(sc["regions"]), "administrative regions"),
        (f"{wl['filings']:,}", f"cases filed, FY{f['fiscal_year']}"),
        (f"{wl['clearance_pct']}%", "statewide clearance rate"),
        (f"{wl['courts_clearance_ge90_pct']}%", "courts with clearance &#8805; 90%"),
        (f"{run['rows_quarantined']:,}", "records quarantined"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><b>{v}</b><span>{label}</span></div>' for v, label in kpis
    )
    sev = {"critical": "&#9888; critical", "warning": "&#9432; warning"}
    findings = (
        _table(
            [{**r, "sev": sev.get(r["severity"], r["severity"])} for r in f["findings"]],
            [
                ("rule_id", "Rule", False),
                ("name", "Check", False),
                ("sev", "Severity", False),
                ("count", "Findings", True),
            ],
        )
        .replace("&amp;#9888;", "&#9888;")
        .replace("&amp;#9432;", "&#9432;")
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Judicial Data Quality &amp; Reporting - FY{f["fiscal_year"]}</title><style>{CSS}</style></head><body><main>
<h1>Judicial Data Quality &amp; Intelligent Reporting</h1>
<p class="sub">FY{f["fiscal_year"]} (Sep 1 - Aug 31) &middot; run <code>{escape(run["run_id"])}</code> &middot;
source: {escape(run["source_label"])} &middot; rules v{escape(run["ruleset_version"])} &middot; {gate}</p>
{banner}
<div class="kpis">{kpi_html}</div>
<h2>Reporting compliance by court type</h2>
<p class="note">Share of expected court-month reports received (any case type).</p>{bars}
<h2>Data-quality findings</h2>{findings}
<p class="note">Critical findings quarantine the affected record; warnings are routed for review.
{run["rows_ingested"]:,} records ingested, {run["rows_loaded"]:,} loaded, {run["rows_quarantined"]:,} quarantined,
{run["missing_reports"]:,} expected reports missing.</p>
<h2>Counties with the most missing court-month reports</h2>
{_table(f["top_missing_counties"], [("county_name", "County", False), ("region", "Region", True), ("missing_court_months", "Missing court-months", True)])}
<h2>Courts with a rising pending caseload</h2>
<p class="note">{f["backlog"]["flagged"]} of {f["backlog"]["tested"]} courts flagged (Mann-Kendall with
autocorrelation correction, Benjamini-Hochberg FDR 5%, growth &#8805; 1% per month). Flags are leads for analyst review,
not findings of fault.</p>
{_table(f["backlog"]["top"], [("court_id", "Court", False), ("court_type", "Type", False), ("first_pending", "Pending (start)", True), ("last_pending", "Pending (end)", True), ("growth_pct_per_month", "Growth %/month", True)])}
<h2>Unusual filing volumes (for review)</h2>
{_table(f["anomalies"], [("rule_id", "Rule", False), ("court_id", "Court", False), ("case_type", "Case type", False), ("period", "Month", False), ("message", "Detail", False)])}
<h2>Method notes</h2>
<p class="note">Clearance rate = dispositions / filings. Aggregate statistics only; no case-level or
personally identifiable data. Every figure is computed from governed SQL over the validated warehouse and
traceable to source-file row numbers via <code>dq_findings</code> and <code>staging_activity</code>.</p>
</main></body></html>"""


def render_markdown(f: dict) -> str:
    run, sc, wl = f["run"], f["scope"], f["workload"]
    lines = [f"# Judicial Data Quality Report - FY{f['fiscal_year']}", ""]
    if f["is_synthetic"]:
        lines += ["> **Synthetic demonstration data** - not Texas court statistics.", ""]
    lines += [
        f"- Run: `{run['run_id']}` | source: {run['source_label']} | rules v{run['ruleset_version']}",
        f"- Publication gate: **{run['gate_status']}** (critical share {run['critical_share']:.4f}, threshold {run['gate_threshold']})",
        f"- Counties reporting: {sc['counties_reporting']} of {sc['counties_total']}; regions: {sc['regions']}",
        f"- FY{f['fiscal_year']} filings {wl['filings']:,}; dispositions {wl['dispositions']:,}; clearance {wl['clearance_pct']}%",
        f"- Records: {run['rows_ingested']:,} ingested, {run['rows_loaded']:,} loaded, {run['rows_quarantined']:,} quarantined, "
        f"{run['missing_reports']:,} expected reports missing",
        "",
        "## Reporting compliance by court type",
        "",
        "| Court type | Expected | Received | % |",
        "|---|---:|---:|---:|",
    ]
    lines += [
        f"| {c['court_type']} | {c['expected']:,} | {c['received']:,} | {c['pct']}% |"
        for c in f["compliance"]
    ]
    lines += [
        "",
        "## Findings by rule",
        "",
        "| Rule | Check | Severity | Count |",
        "|---|---|---|---:|",
    ]
    lines += [
        f"| {r['rule_id']} | {r['name']} | {r['severity']} | {r['count']:,} |"
        for r in f["findings"]
    ]
    return "\n".join(lines) + "\n"


def export_powerbi(conn, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in POWERBI_TABLES:
        p = out_dir / f"{name}.csv"
        warehouse.query(conn, f"SELECT * FROM {name}").to_csv(p, index=False)  # noqa: S608 - fixed allow-list
        paths.append(p)
    return paths


def build_report(conn, site_dir: Path, out_dir: Path) -> dict:
    site_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    facts = compute_facts(conn)
    (site_dir / "index.html").write_text(render_html(facts), encoding="utf-8")
    (out_dir / "report.md").write_text(render_markdown(facts), encoding="utf-8")
    (out_dir / "facts.json").write_text(json.dumps(facts, indent=2, default=str), encoding="utf-8")
    export_powerbi(conn, out_dir / "powerbi")
    return facts


def _unused() -> pd.DataFrame:  # pragma: no cover - keeps pandas import explicit for type checkers
    return pd.DataFrame()
