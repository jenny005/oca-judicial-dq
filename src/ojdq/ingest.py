"""Ingest and schema standardisation.

Counties export court activity in different shapes. This module reads CSV/Excel, maps
header variants onto the canonical schema, normalises categorical values and period
formats, and coerces numerics WITHOUT dropping anything: unparseable values become NaN
and are reported by validation rule DQ002 instead of disappearing silently.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pandas as pd

from .config import (
    CANONICAL_COLUMNS,
    COURT_TYPE_ALIASES,
    HEADER_ALIASES,
    NUMERIC_COLUMNS,
)


class SchemaError(ValueError):
    """Raised when required columns cannot be found after alias mapping."""


def normalize_token(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_raw(path: str | Path) -> pd.DataFrame:
    """Read a CSV or Excel file with every cell as text (no silent type inference)."""
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
        return pd.read_excel(path, dtype=str)
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def normalize_period(values: pd.Series) -> pd.Series:
    """Parse '2024-09', '09/2024', 'Sep 2024', '2024-09-01' ... into 'YYYY-MM' (NaN if bad)."""
    text = values.astype("string").str.strip()
    text = text.mask(text == "")
    parsed = pd.to_datetime(text, errors="coerce", format="mixed")
    return parsed.dt.strftime("%Y-%m")


def standardize(raw: pd.DataFrame, source_file: str = "") -> tuple[pd.DataFrame, dict]:
    """Return (staging frame, info). Staging keeps one row per source row, in file order."""
    rename: dict[str, str] = {}
    for col in raw.columns:
        token = normalize_token(col)
        canon = HEADER_ALIASES.get(token, token)
        if canon in CANONICAL_COLUMNS and canon not in rename.values():
            rename[col] = canon
    df = raw.rename(columns=rename)
    missing = [c for c in CANONICAL_COLUMNS if c not in df.columns]
    if missing:
        raise SchemaError(f"Missing required columns after alias mapping: {', '.join(missing)}")
    df = df[CANONICAL_COLUMNS].copy()

    for col in ("county_id", "court_id", "court_type", "case_type"):
        s = df[col].astype("string").str.strip()
        df[col] = s.mask(s == "")
    df["court_type"] = df["court_type"].map(
        lambda v: (
            COURT_TYPE_ALIASES.get(normalize_token(v), normalize_token(v)) if pd.notna(v) else v
        )
    )
    df["case_type"] = df["case_type"].map(lambda v: normalize_token(v) if pd.notna(v) else v)
    df["period"] = normalize_period(df["period"])

    for col in NUMERIC_COLUMNS:
        cleaned = df[col].astype("string").str.replace(",", "", regex=False).str.strip()
        df[col] = pd.to_numeric(cleaned.mask(cleaned == ""), errors="coerce").astype("float64")

    df.insert(0, "row_id", range(1, len(df) + 1))
    info = {
        "source_file": source_file,
        "renamed_columns": {k: v for k, v in rename.items() if k != v},
        "rows": len(df),
    }
    return df, info


def resolve_county_ids(df: pd.DataFrame, ref_counties: pd.DataFrame) -> pd.DataFrame:
    """If the county column holds county NAMES (common in exports), map them to county_id."""
    ids = set(ref_counties["county_id"])
    values = set(df["county_id"].dropna().unique())
    if values and not (values & ids):
        by_name = {
            normalize_token(n): i
            for n, i in zip(ref_counties["county_name"], ref_counties["county_id"], strict=True)
        }
        mapped = df["county_id"].map(
            lambda v: by_name.get(normalize_token(v), v) if pd.notna(v) else v
        )
        df = df.assign(county_id=mapped)
    return df
