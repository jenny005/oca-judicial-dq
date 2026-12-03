"""Rule-based data validation.

Every rule returns findings in one shared shape. Critical findings that point at a source
row quarantine that row (it is kept in staging, excluded from the fact table). Rule IDs are
stable and documented in docs/RULES.md; a test keeps the two in sync.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import (
    COURT_CASE_TYPES,
    KEY_COLUMNS,
    NUMERIC_COLUMNS,
    month_index,
    month_range,
)

CRITICAL, WARNING = "critical", "warning"
FINDING_COLUMNS = [
    "rule_id",
    "severity",
    "row_id",
    "county_id",
    "court_id",
    "case_type",
    "period",
    "message",
]


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: str
    name: str
    description: str


RULES: dict[str, Rule] = {
    r.rule_id: r
    for r in (
        Rule(
            "DQ002",
            CRITICAL,
            "missing_or_unparseable",
            "A required value is empty, non-numeric, or not a whole number.",
        ),
        Rule(
            "DQ003",
            CRITICAL,
            "negative_count",
            "pending_begin, added, disposed or pending_end is negative.",
        ),
        Rule(
            "DQ004",
            CRITICAL,
            "balance_equation",
            "pending_begin + added - disposed + adjustments must equal pending_end.",
        ),
        Rule(
            "DQ005",
            WARNING,
            "continuity_break",
            "pending_begin must equal the previous month's pending_end.",
        ),
        Rule(
            "DQ006",
            CRITICAL,
            "duplicate_record",
            "Court + case type + month appears more than once (first kept).",
        ),
        Rule(
            "DQ007",
            CRITICAL,
            "referential_integrity",
            "County, court, court type or case type is not in the reference data.",
        ),
        Rule(
            "DQ008",
            CRITICAL,
            "missing_report",
            "An expected court + case type + month report was never received.",
        ),
        Rule(
            "DQ101",
            WARNING,
            "volume_anomaly",
            "Monthly filings deviate sharply from the series' own robust baseline.",
        ),
        Rule(
            "DQ102",
            WARNING,
            "suspicious_zero_report",
            "All-zero activity from a court that normally reports substantial volume.",
        ),
    )
}


def empty_findings() -> pd.DataFrame:
    return pd.DataFrame(columns=FINDING_COLUMNS)


def findings_from_mask(df: pd.DataFrame, mask, rule_id: str, message) -> pd.DataFrame:
    sub = df.loc[mask, ["row_id", "county_id", "court_id", "case_type", "period"]].copy()
    if sub.empty:
        return empty_findings()
    sub.insert(0, "rule_id", rule_id)
    sub.insert(1, "severity", RULES[rule_id].severity)
    sub["message"] = message(sub) if callable(message) else message
    return sub[FINDING_COLUMNS]


def _numerics_ok(df: pd.DataFrame) -> pd.Series:
    return df[NUMERIC_COLUMNS].notna().all(axis=1)


def check_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    cols = NUMERIC_COLUMNS + ["period", "county_id", "court_id", "court_type", "case_type"]
    bad = df[cols].isna()
    bad[NUMERIC_COLUMNS] |= (df[NUMERIC_COLUMNS].fillna(0) % 1) != 0
    mask = bad.any(axis=1)
    return findings_from_mask(
        df,
        mask,
        "DQ002",
        lambda sub: bad.loc[sub.index].apply(
            lambda r: "missing/invalid: " + ", ".join(r.index[r.to_numpy()]), axis=1
        ),
    )


def check_negative(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["pending_begin", "added", "disposed", "pending_end"]
    neg = df[cols] < 0
    return findings_from_mask(
        df,
        neg.any(axis=1),
        "DQ003",
        lambda sub: neg.loc[sub.index].apply(
            lambda r: "negative: " + ", ".join(r.index[r.to_numpy()]), axis=1
        ),
    )


def check_balance(df: pd.DataFrame) -> pd.DataFrame:
    expected = df["pending_begin"] + df["added"] - df["disposed"] + df["adjustments"]
    diff = df["pending_end"] - expected
    mask = _numerics_ok(df) & (diff != 0)
    return findings_from_mask(
        df,
        mask,
        "DQ004",
        lambda sub: [
            f"pending_end {df.at[i, 'pending_end']:.0f} != computed {expected[i]:.0f} (diff {diff[i]:+.0f})"
            for i in sub.index
        ],
    )


def check_duplicates(df: pd.DataFrame) -> pd.Series:
    return df.duplicated(KEY_COLUMNS, keep="first") & df["period"].notna()


def findings_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    return findings_from_mask(
        df, check_duplicates(df), "DQ006", "duplicate court/case type/month; first occurrence kept"
    )


def check_continuity(df: pd.DataFrame) -> pd.DataFrame:
    d = df.loc[~check_duplicates(df) & _numerics_ok(df) & df["period"].notna()].copy()
    if d.empty:
        return empty_findings()
    d["_m"] = d["period"].map(month_index)
    d = d.sort_values(["court_id", "case_type", "_m"])
    grp = d.groupby(["court_id", "case_type"], sort=False)
    prev_end, prev_m = grp["pending_end"].shift(), grp["_m"].shift()
    mask = ((d["_m"] - prev_m) == 1) & (d["pending_begin"] != prev_end)
    return findings_from_mask(
        d,
        mask,
        "DQ005",
        lambda sub: [
            f"pending_begin {d.at[i, 'pending_begin']:.0f} != prior month pending_end {prev_end[i]:.0f}"
            for i in sub.index
        ],
    )


def check_reference(df: pd.DataFrame, counties: pd.DataFrame, courts: pd.DataFrame) -> pd.DataFrame:
    court_map = courts.set_index("court_id")
    unknown_county = ~df["county_id"].isin(set(counties["county_id"]))
    unknown_court = ~df["court_id"].isin(court_map.index)
    ref_county = df["court_id"].map(court_map["county_id"])
    ref_type = df["court_id"].map(court_map["court_type"])
    county_mismatch = ~unknown_court & (ref_county != df["county_id"]) & ~unknown_county
    type_mismatch = ~unknown_court & (ref_type != df["court_type"])
    pairs = {(t, c) for t, cs in COURT_CASE_TYPES.items() for c in cs}
    bad_case = ~pd.Series(
        list(zip(df["court_type"], df["case_type"], strict=True)), index=df.index
    ).isin(pairs)
    reason = pd.Series("", index=df.index)
    for flag, text in (
        (
            bad_case & df["case_type"].notna() & ~type_mismatch,
            "case type not expected for this court type",
        ),
        (type_mismatch, "court type differs from reference"),
        (county_mismatch, "court belongs to a different county in reference"),
        (unknown_court, "court_id not in reference"),
        (unknown_county, "county_id not in reference"),
    ):
        reason = reason.mask(flag, text)  # later entries (more fundamental) win
    mask = reason != ""
    return findings_from_mask(df, mask, "DQ007", lambda sub: reason.loc[sub.index])


def check_completeness(
    df: pd.DataFrame, courts: pd.DataFrame, start: str | None = None, end: str | None = None
) -> pd.DataFrame:
    periods_seen = df["period"].dropna()
    if periods_seen.empty and not (start and end):
        return empty_findings()
    start = start or periods_seen.min()
    end = end or periods_seen.max()
    grid = pd.DataFrame({"period": month_range(start, end)})
    cases = pd.DataFrame(
        [(t, c) for t, cs in COURT_CASE_TYPES.items() for c in cs],
        columns=["court_type", "case_type"],
    )
    expected = courts.merge(cases, on="court_type").merge(grid, how="cross")
    present = df[KEY_COLUMNS].drop_duplicates().assign(_present=True)
    merged = expected.merge(present, on=KEY_COLUMNS, how="left")
    gone = merged[merged["_present"].isna()].copy()
    if gone.empty:
        return empty_findings()
    gone["rule_id"] = "DQ008"
    gone["severity"] = CRITICAL
    gone["row_id"] = pd.NA
    gone["message"] = (
        "no report received for "
        + gone["court_id"]
        + " / "
        + gone["case_type"]
        + " / "
        + gone["period"]
    )
    return gone[FINDING_COLUMNS]


def validate(
    df: pd.DataFrame,
    counties: pd.DataFrame,
    courts: pd.DataFrame,
    expected_start: str | None = None,
    expected_end: str | None = None,
) -> pd.DataFrame:
    parts = [
        check_missing_values(df),
        check_negative(df),
        check_balance(df),
        check_continuity(df),
        findings_duplicates(df),
        check_reference(df, counties, courts),
        check_completeness(df, courts, expected_start, expected_end),
    ]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return empty_findings()
    return pd.concat(parts, ignore_index=True)[FINDING_COLUMNS]


def critical_row_ids(findings: pd.DataFrame) -> set[int]:
    crit = findings[(findings["severity"] == CRITICAL) & findings["row_id"].notna()]
    return {int(x) for x in crit["row_id"]}
