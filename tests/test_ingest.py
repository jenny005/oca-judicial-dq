import pandas as pd
import pytest

from ojdq import ingest


def raw(**cols):
    return pd.DataFrame(cols)


def test_header_aliases_and_value_normalisation():
    df = raw(
        **{
            "County": ["001"],
            "Court": ["001-D1"],
            "Court Level": ["District Court"],
            "Case Category": ["Civil "],
            "Reporting Period": ["Sep 2024"],
            "Cases Pending Beginning": ["1,000"],
            "Cases Filed": ["200"],
            "Cases Disposed": ["150"],
            "Adjustment": [""],
            "Cases Pending End": ["1050"],
        }
    )
    out, info = ingest.standardize(df)
    row = out.iloc[0]
    assert row["court_type"] == "district"
    assert row["case_type"] == "civil"
    assert row["period"] == "2024-09"
    assert row["pending_begin"] == 1000
    assert pd.isna(row["adjustments"])  # empty stays missing; DQ002 reports it
    assert info["renamed_columns"]["Cases Filed"] == "added"


@pytest.mark.parametrize("text", ["2024-09", "09/2024", "Sep 2024", "2024-09-01", "September 2024"])
def test_period_formats(text):
    assert ingest.normalize_period(pd.Series([text])).iloc[0] == "2024-09"


def test_bad_period_becomes_missing():
    assert pd.isna(ingest.normalize_period(pd.Series(["not a date"])).iloc[0])


def test_unparseable_numbers_become_nan_not_dropped():
    df = raw(
        county_id=["1"],
        court_id=["c"],
        court_type=["district"],
        case_type=["civil"],
        period=["2024-09"],
        pending_begin=["12x"],
        added=["5"],
        disposed=["1"],
        adjustments=["0"],
        pending_end=["4"],
    )
    out, _ = ingest.standardize(df)
    assert len(out) == 1 and pd.isna(out.loc[0, "pending_begin"])


def test_missing_columns_raise():
    with pytest.raises(ingest.SchemaError, match="pending_end"):
        ingest.standardize(raw(county_id=["1"]))


def test_county_names_resolve_to_ids():
    ref = pd.DataFrame({"county_id": ["001", "002"], "county_name": ["Harris", "Bexar"]})
    df = pd.DataFrame({"county_id": ["harris", "BEXAR"]})
    assert ingest.resolve_county_ids(df, ref)["county_id"].tolist() == ["001", "002"]


def test_excel_roundtrip(tmp_path):
    pytest.importorskip("openpyxl")
    p = tmp_path / "x.xlsx"
    pd.DataFrame({"a": ["1"], "b": ["2"]}).to_excel(p, index=False)
    assert ingest.read_raw(p).shape == (1, 2)


def test_sha256_is_stable(tmp_path):
    p = tmp_path / "f.csv"
    p.write_text("a,b\n1,2\n")
    assert ingest.sha256_file(p) == ingest.sha256_file(p) and len(ingest.sha256_file(p)) == 64
