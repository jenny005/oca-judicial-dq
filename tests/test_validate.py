"""Rule unit tests (hand-built frames) and defect-detection recall/precision on synthetic data."""

import pandas as pd

from conftest import keys
from ojdq import anomaly, synth, validate


def frame(rows):
    base = dict(
        county_id="001",
        court_id="001-D1",
        court_type="district",
        case_type="civil",
        period="2024-09",
        pending_begin=100.0,
        added=20.0,
        disposed=15.0,
        adjustments=0.0,
        pending_end=105.0,
    )
    df = pd.DataFrame([{**base, **r} for r in rows])
    df.insert(0, "row_id", range(1, len(df) + 1))
    return df


COUNTIES = pd.DataFrame(
    {"county_id": ["001"], "county_name": ["Synthetic County 001"], "region": [1]}
)
COURTS = pd.DataFrame({"court_id": ["001-D1"], "county_id": ["001"], "court_type": ["district"]})


def rules_hit(df, **kw):
    return set(validate.validate(df, COUNTIES, COURTS, **kw)["rule_id"])


def test_balanced_row_has_no_row_level_findings():
    f = validate.validate(frame([{}]), COUNTIES, COURTS, "2024-09", "2024-09")
    assert f[f["rule_id"] != "DQ008"].empty  # DQ008 fires only for the other case types


def test_balance_equation_including_adjustments():
    assert "DQ004" in rules_hit(frame([{"pending_end": 120.0}]))
    assert "DQ004" not in rules_hit(frame([{"adjustments": 5.0, "pending_end": 110.0}]))


def test_negative_and_missing_and_fractional():
    assert "DQ003" in rules_hit(frame([{"added": -1.0, "pending_end": 84.0}]))
    assert "DQ002" in rules_hit(frame([{"disposed": float("nan")}]))
    assert "DQ002" in rules_hit(frame([{"added": 20.5, "pending_end": 105.5}]))


def test_duplicate_keeps_first_and_flags_second():
    f = validate.validate(frame([{}, {}]), COUNTIES, COURTS)
    dup = f[f["rule_id"] == "DQ006"]
    assert dup["row_id"].tolist() == [2]


def test_continuity_only_when_months_are_consecutive():
    a = {"period": "2024-09"}
    b = {"period": "2024-10", "pending_begin": 999.0, "pending_end": 999.0 + 5}
    assert "DQ005" in rules_hit(frame([a, b]))
    gap = {"period": "2024-11", "pending_begin": 999.0, "pending_end": 999.0 + 5}
    assert "DQ005" not in rules_hit(frame([a, gap]))


def test_reference_integrity():
    assert "DQ007" in rules_hit(frame([{"county_id": "999"}]))
    assert "DQ007" in rules_hit(frame([{"court_id": "nope"}]))
    assert "DQ007" in rules_hit(frame([{"case_type": "tax"}]))


def test_completeness_reports_missing_months():
    df = frame([{"period": "2024-09"}, {"period": "2024-11"}])
    f = validate.validate(df, COUNTIES, COURTS, "2024-09", "2024-11")
    missing = f[(f["rule_id"] == "DQ008") & (f["case_type"] == "civil")]
    assert missing["period"].tolist() == ["2024-10"]


def test_only_critical_row_findings_quarantine():
    f = validate.validate(frame([{"pending_end": 120.0}]), COUNTIES, COURTS)
    assert validate.critical_row_ids(f) == {1}


# --- ground-truth defect detection --------------------------------------------------------
def test_clean_data_has_zero_findings(clean_ds):
    from ojdq import ingest

    staged, _ = ingest.standardize(clean_ds.activity.astype(str))
    assert validate.validate(staged, clean_ds.counties, clean_ds.courts).empty


def test_every_injected_defect_is_found_and_nothing_else(dirty, dirty_staged):
    _, findings = dirty_staged
    ledger = dirty.ledger

    def injected(*kinds):
        return keys(ledger[ledger["defect_type"].isin(kinds)])

    def flagged(rule):
        sub = findings[findings["rule_id"] == rule]
        return keys(sub)

    assert flagged("DQ004") == injected(
        "balance_error", "negative_value"
    )  # exact: no misses, no false alarms
    assert flagged("DQ003") == injected("negative_value")
    assert flagged("DQ006") == injected("duplicate")
    assert flagged("DQ007") == injected("unknown_county")
    assert flagged("DQ008") == injected("missing_report")
    assert injected("continuity_break") <= flagged(
        "DQ005"
    )  # knock-on flags after balance errors are expected


def test_statistical_anomalies_are_found(dirty, dirty_staged):
    staged, findings = dirty_staged
    clean = staged[~staged["row_id"].isin(validate.critical_row_ids(findings))]
    vol = anomaly.volume_findings(clean)
    ledger = dirty.ledger
    for defect, rule in (("volume_spike", "DQ101"), ("zero_report", "DQ102")):
        want = keys(ledger[ledger["defect_type"] == defect])
        got = keys(vol[vol["rule_id"] == rule])
        assert want <= got, f"{defect}: missed {want - got}"


def test_every_synth_defect_has_a_rule():
    assert set(synth.EXPECTED_RULE.values()) <= set(validate.RULES)
