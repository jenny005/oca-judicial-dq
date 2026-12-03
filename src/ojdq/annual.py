"""Quality checks for OCA's public annual court performance-measures export.

The export has one row per court per fiscal year (added, disposed, reactivated, placed on
inactive status, internal transfers, totals and a clearance rate). It is public, aggregate data
and contains no individual case information. The checks here were designed by looking at a real
export (FY2025): they target problems that actually occur in it, not hypothetical ones.

Findings use a shape close to ``validate.py`` so reports can treat both alike, but a row is
identified by its position in the file (1-based data row), not by court + month.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from .validate import CRITICAL, WARNING, Rule

ANNUAL_RULESET_VERSION = "annual-1.0.0"

ANNUAL_RULES: dict[str, Rule] = {
    r.rule_id: r
    for r in (
        Rule("AN001", CRITICAL, "no_data_reported", "Added or Disposed is blank for the court."),
        Rule(
            "AN002",
            CRITICAL,
            "flow_identity",
            "Total incoming must equal added + reactivated + transfers in, and total outgoing "
            "must equal disposed + placed on inactive + transfers out.",
        ),
        Rule(
            "AN003",
            WARNING,
            "clearance_mismatch",
            "Reported clearance rate differs from outgoing / incoming recomputed from the "
            "component columns.",
        ),
        Rule(
            "AN004",
            WARNING,
            "court_name_hygiene",
            "Court name has a wrong ordinal suffix (e.g. 61th), a typo, or a doubled ordinal.",
        ),
        Rule(
            "AN005",
            WARNING,
            "duplicate_court_name",
            "The same court name appears more than once in a region; confirm each row is a "
            "separate reporting unit.",
        ),
        Rule(
            "AN006",
            WARNING,
            "date_quality",
            "A date is stored as a spreadsheet serial number, or the judge assumed the role "
            "before the court was created.",
        ),
        Rule(
            "AN007",
            WARNING,
            "extreme_clearance",
            "Clearance rate is at least 200% or at most 50% for a court with real volume.",
        ),
        Rule(
            "AN008",
            WARNING,
            "zero_activity",
            "Added and Disposed are both zero for the whole year.",
        ),
    )
}

FINDING_COLUMNS = ["rule_id", "severity", "row", "ajr", "court", "message"]
MIN_VOLUME_FOR_EXTREME = 50
EXTREME_HIGH, EXTREME_LOW = 200, 50

HEADER_ALIASES = {
    "ajr": "ajr",
    "administrative judicial region": "ajr",
    "court name": "court",
    "court": "court",
    "court creation date": "created",
    "date judge assumed role": "judge_assumed",
    "added": "added",
    "disposed": "disposed",
    "reactivated": "reactivated",
    "placed on inactive status": "inactive",
    "internal transfers in": "transfers_in",
    "internal transferred out": "transfers_out",
    "internal transfers out": "transfers_out",
    "total incoming cases": "total_in",
    "total outgoing cases": "total_out",
    "clearance rate": "clearance",
}
NUMERIC = [
    "added",
    "disposed",
    "reactivated",
    "inactive",
    "transfers_in",
    "transfers_out",
    "total_in",
    "total_out",
    "clearance",
]
REQUIRED = ["ajr", "court", "added", "disposed"]


def _decode(raw: bytes) -> str:
    """Tableau 'crosstab' exports are UTF-16 with tabs; accept UTF-8 and commas as well."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _to_number(series: pd.Series) -> pd.Series:
    cleaned = series.astype(str).str.replace(",", "", regex=False).str.replace("%", "", regex=False)
    return pd.to_numeric(cleaned.str.strip().replace("", pd.NA), errors="coerce")


def read_export(path: str | Path) -> pd.DataFrame:
    """Read the export into canonical columns. Raises ValueError if required columns are absent."""
    text = _decode(Path(path).read_bytes())
    first = text.splitlines()[0] if text else ""
    sep = "\t" if first.count("\t") >= 3 else ","
    raw = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    rename = {
        c: HEADER_ALIASES[c.strip().lower()]
        for c in raw.columns
        if c.strip().lower() in HEADER_ALIASES
    }
    df = raw.rename(columns=rename)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(f"export is missing required columns: {missing}")
    for col in ("created", "judge_assumed"):
        if col not in df.columns:
            df[col] = ""
    for col in NUMERIC:
        df[col] = _to_number(df[col]) if col in df.columns else float("nan")
    df["court_raw"] = df["court"]
    df["multi_county"] = df["court_raw"].str.contains("*", regex=False)
    df["updated_after_publication"] = df["court_raw"].str.contains("◊", regex=False)
    df["court"] = (
        df["court_raw"]
        .str.replace("*", "", regex=False)
        .str.replace("◊", "", regex=False)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )
    df.insert(0, "row", range(1, len(df) + 1))
    return df


def _findings(df: pd.DataFrame, mask, rule_id: str, messages) -> pd.DataFrame:
    sub = df.loc[mask, ["row", "ajr", "court"]].copy()
    if sub.empty:
        return pd.DataFrame(columns=FINDING_COLUMNS)
    sub.insert(0, "severity", ANNUAL_RULES[rule_id].severity)
    sub.insert(0, "rule_id", rule_id)
    msgs = messages(df.loc[mask]) if callable(messages) else messages
    sub["message"] = list(msgs) if not isinstance(msgs, str) else msgs
    return sub[FINDING_COLUMNS]


def recomputed_clearance(df: pd.DataFrame) -> pd.Series:
    """Outgoing / incoming (%) from components; blank components count as zero."""
    inc = df["added"] + df["reactivated"].fillna(0) + df["transfers_in"].fillna(0)
    out = df["disposed"] + df["inactive"].fillna(0) + df["transfers_out"].fillna(0)
    return (out / inc.where(inc > 0) * 100).round()


def _ordinal_suffix(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def name_problem(name: str) -> str | None:
    m = re.match(r"^(\d+)(st|nd|rd|th) (\d+)(st|nd|rd|th) ", name)
    if m:
        return "doubled ordinal in court name"
    m = re.match(r"^(\d+)(st|nd|rd|th)\b", name)
    if m and m.group(2) != _ordinal_suffix(int(m.group(1))):
        return f"wrong ordinal suffix '{m.group(1)}{m.group(2)}'"
    if re.search(r"Distric t|Distict|Dstrict", name):
        return "misspelled 'District'"
    return None


def check_export(df: pd.DataFrame) -> pd.DataFrame:
    """Run all annual rules; returns one row per finding."""
    parts = []

    blank = df["added"].isna() | df["disposed"].isna()
    parts.append(_findings(df, blank, "AN001", "Added and/or Disposed is blank"))

    comp_in = df["added"] + df["reactivated"] + df["transfers_in"]
    comp_out = df["disposed"] + df["inactive"] + df["transfers_out"]
    bad_in = df["total_in"].notna() & comp_in.notna() & (df["total_in"] != comp_in)
    bad_out = df["total_out"].notna() & comp_out.notna() & (df["total_out"] != comp_out)

    def identity_msgs(sub: pd.DataFrame):
        out = []
        for i in sub.index:
            bits = []
            if bad_in[i]:
                bits.append(
                    f"total incoming {df.at[i, 'total_in']:,.0f} vs components {comp_in[i]:,.0f}"
                )
            if bad_out[i]:
                bits.append(
                    f"total outgoing {df.at[i, 'total_out']:,.0f} vs components {comp_out[i]:,.0f}"
                )
            out.append("; ".join(bits))
        return out

    parts.append(_findings(df, bad_in | bad_out, "AN002", identity_msgs))

    recomputed = recomputed_clearance(df)
    mismatch = (
        df["clearance"].notna() & recomputed.notna() & ((df["clearance"] - recomputed).abs() > 1)
    )
    parts.append(
        _findings(
            df,
            mismatch,
            "AN003",
            lambda s: [
                f"reported {df.at[i, 'clearance']:.0f}% vs recomputed {recomputed[i]:.0f}%"
                for i in s.index
            ],
        )
    )

    problems = df["court"].map(name_problem)
    parts.append(_findings(df, problems.notna(), "AN004", lambda s: [problems[i] for i in s.index]))

    key = df["court"].str.lower()
    group_size = df.groupby([df["ajr"], key])["row"].transform("count")
    parts.append(
        _findings(
            df,
            group_size > 1,
            "AN005",
            lambda s: [
                f"name appears {group_size[i]} times in region {df.at[i, 'ajr']}" for i in s.index
            ],
        )
    )

    created = pd.to_datetime(df["created"], format="%m/%d/%Y", errors="coerce")
    judge = pd.to_datetime(df["judge_assumed"], format="%m/%d/%Y", errors="coerce")
    serial = df["created"].str.fullmatch(r"\d{5}") | df["judge_assumed"].str.fullmatch(r"\d{5}")
    before = judge.notna() & created.notna() & (judge < created)
    date_msg = pd.Series("", index=df.index)
    date_msg[serial] = "date stored as a spreadsheet serial number"
    date_msg[before] = "judge assumed role before the court was created"
    parts.append(_findings(df, serial | before, "AN006", lambda s: [date_msg[i] for i in s.index]))

    incoming = df["added"].fillna(0) + df["reactivated"].fillna(0)
    shown = df["clearance"].where(df["clearance"].notna(), recomputed)
    extreme = (incoming >= MIN_VOLUME_FOR_EXTREME) & (
        (shown >= EXTREME_HIGH) | (shown <= EXTREME_LOW)
    )
    parts.append(
        _findings(
            df,
            extreme,
            "AN007",
            lambda s: [
                f"clearance {shown[i]:.0f}% on {incoming[i]:,.0f} incoming" for i in s.index
            ],
        )
    )

    zero = (df["added"] == 0) & (df["disposed"] == 0)
    parts.append(_findings(df, zero, "AN008", "Added and Disposed are both zero"))

    out = (
        pd.concat([p for p in parts if not p.empty], ignore_index=True)
        if any(not p.empty for p in parts)
        else pd.DataFrame(columns=FINDING_COLUMNS)
    )
    return out.sort_values(["row", "rule_id"], ignore_index=True)


def summarize(df: pd.DataFrame, findings: pd.DataFrame) -> dict:
    by_rule = findings.groupby("rule_id").size().to_dict() if len(findings) else {}
    critical_rows = (
        findings.loc[findings["severity"] == CRITICAL, "row"].nunique() if len(findings) else 0
    )
    comp_in = df["added"] + df["reactivated"] + df["transfers_in"]
    comp_out = df["disposed"] + df["inactive"] + df["transfers_out"]
    comparable = int(
        (
            df["total_in"].notna() & df["total_out"].notna() & comp_in.notna() & comp_out.notna()
        ).sum()
    )
    shown = int(df["clearance"].notna().sum())
    return {
        "ruleset": ANNUAL_RULESET_VERSION,
        "rows": int(len(df)),
        "regions": int(df["ajr"].nunique()),
        "rows_with_critical_finding": int(critical_rows),
        "findings_by_rule": by_rule,
        "identity_comparable_rows": comparable,
        "clearance_rows_with_value": shown,
        "totals": {
            "added": float(df["added"].sum()),
            "disposed": float(df["disposed"].sum()),
        },
    }


def render_markdown(summary: dict, findings: pd.DataFrame, source: str) -> str:
    lines = [
        "# Annual export quality report",
        "",
        f"Source: `{source}`  |  rows: {summary['rows']:,}  |  rule set {summary['ruleset']}",
        "",
        "| Rule | Severity | Name | Findings |",
        "|---|---|---|---|",
    ]
    for rule in ANNUAL_RULES.values():
        n = summary["findings_by_rule"].get(rule.rule_id, 0)
        lines.append(f"| {rule.rule_id} | {rule.severity} | {rule.name} | {n} |")
    lines += [
        "",
        f"Rows with at least one critical finding: {summary['rows_with_critical_finding']:,}",
        "",
    ]
    if len(findings):
        lines += [
            "## First 50 findings",
            "",
            "| Row | Region | Court | Rule | Detail |",
            "|---|---|---|---|---|",
        ]
        for _, r in findings.head(50).iterrows():
            lines.append(
                f"| {r['row']} | {r['ajr']} | {r['court']} | {r['rule_id']} | {r['message']} |"
            )
    return "\n".join(lines) + "\n"
