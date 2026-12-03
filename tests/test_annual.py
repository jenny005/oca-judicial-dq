"""Tests for the annual court performance export checks.

The sample below is invented (made-up courts and numbers) but has the same layout and the same
kinds of defects that were found in the real public FY2025 export.
"""

import json

import pytest

from ojdq import annual, cli

HEADER = [
    "AJR",
    "Court Name",
    "Court Creation Date",
    "Date Judge Assumed Role",
    "Added",
    "Disposed",
    "Reactivated",
    "Placed on Inactive Status",
    "Internal Transfers In",
    "Internal Transferred Out",
    "Total Incoming Cases",
    "Total Outgoing Cases",
    "Clearance Rate",
]
ROWS = [
    # 1 clean: identity holds, clearance = 2425/2501 = 97%
    [
        "1",
        "14th District Court",
        "6/29/1985",
        "1/1/2009",
        "2,074",
        "1,980",
        "425",
        "436",
        "2",
        "9",
        "2,501",
        "2,425",
        "97%",
    ],
    # 2 clean, transfers blank (county court style)
    ["1", "Zeta County Court", "NA", "1/1/2023", "300", "280", "20", "30", "", "", "", "", "97%"],
    # 3 identity broken: total incoming far too small
    [
        "1",
        "Alpha County Court at Law No. 1",
        "1/1/1990",
        "1/1/2000",
        "2,090",
        "2,019",
        "750",
        "788",
        "0",
        "0",
        "253",
        "225",
        "99%",
    ],
    # 4 blank row
    ["1", "Beta County Court", "NA", "1/1/2023", "", "", "", "", "", "", "", "", ""],
    # 5 wrong ordinal + serial date + judge before creation
    [
        "2",
        "61th District Court",
        "28216",
        "1/1/1970",
        "1,000",
        "1,000",
        "0",
        "0",
        "0",
        "0",
        "1,000",
        "1,000",
        "100%",
    ],
    [
        "2",
        "Gamma District Court",
        "1/1/2020",
        "1/1/2019",
        "900",
        "950",
        "10",
        "10",
        "0",
        "0",
        "910",
        "960",
        "105%",
    ],
    # 7 duplicate name pair (multi-county court) with extreme clearance
    [
        "2",
        "5th District Court*",
        "NA",
        "1/1/2015",
        "400",
        "1,300",
        "0",
        "0",
        "0",
        "0",
        "400",
        "1,300",
        "325%",
    ],
    [
        "2",
        "5th District Court*",
        "9/1/1977",
        "1/1/2015",
        "500",
        "500",
        "0",
        "0",
        "0",
        "0",
        "500",
        "500",
        "100%",
    ],
    # 9 zero activity
    ["2", "Delta County Court", "NA", "1/1/2023", "0", "0", "0", "0", "", "", "", "", ""],
    # 10 reported clearance disagrees with components
    [
        "2",
        "Epsilon District Court",
        "1/1/2000",
        "1/1/2001",
        "1,000",
        "1,000",
        "0",
        "0",
        "0",
        "0",
        "1,000",
        "1,000",
        "150%",
    ],
]


def write_export(path, rows=ROWS, header=HEADER, encoding="utf-16", sep="\t"):
    text = "\n".join(sep.join(r) for r in [header, *rows]) + "\n"
    path.write_bytes(text.encode(encoding))
    return path


@pytest.fixture
def export(tmp_path):
    return write_export(tmp_path / "EXPORT.csv")


@pytest.fixture
def findings(export):
    df = annual.read_export(export)
    return df, annual.check_export(df)


def rows_for(findings_df, rule):
    return set(findings_df.loc[findings_df["rule_id"] == rule, "row"])


def test_reads_utf16_tab_and_utf8_comma(tmp_path):
    a = annual.read_export(write_export(tmp_path / "a.csv"))
    assert len(a) == len(ROWS)
    assert a.loc[0, "added"] == 2074 and a.loc[0, "clearance"] == 97
    simple = [
        [
            "1",
            "3rd District Court",
            "NA",
            "1/1/2020",
            "10",
            "12",
            "0",
            "0",
            "0",
            "0",
            "10",
            "12",
            "120%",
        ]
    ]
    b = annual.read_export(write_export(tmp_path / "b.csv", rows=simple, encoding="utf-8", sep=","))
    assert b.loc[0, "disposed"] == 12 and b.loc[0, "clearance"] == 120


def test_missing_required_column_is_rejected(tmp_path):
    path = write_export(tmp_path / "bad.csv", rows=[["1", "x"]], header=["AJR", "Court Name"])
    with pytest.raises(ValueError, match="missing required columns"):
        annual.read_export(path)


def test_markers_are_stripped_but_remembered(tmp_path):
    rows = [
        [
            "1",
            "7th District Court* ◊",
            "NA",
            "1/1/2020",
            "1",
            "1",
            "0",
            "0",
            "0",
            "0",
            "1",
            "1",
            "100%",
        ]
    ]
    df = annual.read_export(write_export(tmp_path / "m.csv", rows=rows))
    assert df.loc[0, "court"] == "7th District Court"
    assert df.loc[0, "multi_county"] and df.loc[0, "updated_after_publication"]


def test_blank_row_is_critical(findings):
    _, f = findings
    assert rows_for(f, "AN001") == {4}


def test_identity_rule_flags_only_the_inconsistent_row(findings):
    _, f = findings
    assert rows_for(f, "AN002") == {3}
    msg = f.loc[f["rule_id"] == "AN002", "message"].iloc[0]
    assert "total incoming 253" in msg and "2,840" in msg


def test_identity_skipped_when_totals_blank(findings):
    _, f = findings
    assert 2 not in rows_for(f, "AN002")


def test_clearance_mismatch_uses_components(findings):
    _, f = findings
    assert rows_for(f, "AN003") == {10}


def test_blank_components_count_as_zero_for_clearance(findings):
    df, _ = findings
    assert annual.recomputed_clearance(df).iloc[1] == 97  # (280+30)/(300+20)


def test_name_hygiene(findings):
    _, f = findings
    assert rows_for(f, "AN004") == {5}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("61th District Court", "wrong ordinal"),
        ("2nd 1st District Court", "doubled"),
        ("403rd Distric tCourt", "misspelled"),
        ("316th Distict Court", "misspelled"),
        ("11th District Court", None),
        ("22nd District Court", None),
        ("101st District Court", None),
        ("112th District Court", None),
        ("Zeta County Court", None),
    ],
)
def test_name_problem(name, expected):
    got = annual.name_problem(name)
    assert (got is None) if expected is None else (expected in got)


def test_duplicate_names_in_region(findings):
    _, f = findings
    assert rows_for(f, "AN005") == {7, 8}


def test_date_quality(findings):
    _, f = findings
    assert rows_for(f, "AN006") == {5, 6}
    kinds = set(f.loc[f["rule_id"] == "AN006", "message"])
    assert any("serial" in k for k in kinds) and any("before" in k for k in kinds)


def test_extreme_clearance_needs_real_volume(findings, tmp_path):
    _, f = findings
    assert rows_for(f, "AN007") == {7}
    tiny = [["1", "Tiny County Court", "NA", "1/1/2023", "13", "1", "0", "0", "", "", "", "", "8%"]]
    df = annual.read_export(write_export(tmp_path / "t.csv", rows=tiny))
    assert annual.check_export(df).empty


def test_zero_activity(findings):
    _, f = findings
    assert rows_for(f, "AN008") == {9}


def test_summary_and_markdown(findings):
    df, f = findings
    s = annual.summarize(df, f)
    assert s["rows"] == len(ROWS) and s["regions"] == 2
    assert s["findings_by_rule"]["AN002"] == 1
    assert s["rows_with_critical_finding"] == 2  # rows 3 (identity) and 4 (blank)
    md = annual.render_markdown(s, f, "EXPORT.csv")
    assert "AN002" in md and "First 50 findings" in md


def test_clean_export_has_no_findings(tmp_path):
    df = annual.read_export(write_export(tmp_path / "c.csv", rows=ROWS[:2]))
    f = annual.check_export(df)
    assert f.empty
    assert annual.summarize(df, f)["rows_with_critical_finding"] == 0
    assert "Rows with at least one critical finding: 0" in annual.render_markdown(
        annual.summarize(df, f), f, "x"
    )


def test_cli_annual_report_only_and_strict(export, tmp_path, capsys):
    out = tmp_path / "out"
    assert cli.main(["annual", "--input", str(export), "--out", str(out)]) == 0
    assert (out / "annual_findings.csv").exists() and (out / "annual_report.md").exists()
    summary = json.loads((out / "annual_summary.json").read_text())
    assert summary["rows"] == len(ROWS)
    assert cli.main(["annual", "--input", str(export), "--out", str(out), "--gate", "strict"]) == 2
    assert "FAILED" in capsys.readouterr().err
