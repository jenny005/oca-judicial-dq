"""SQLite judicial data warehouse: schema, loading, and read helpers."""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path

import pandas as pd

from .config import fiscal_quarter, fiscal_year


def _sql(name: str) -> str:
    return resources.files("ojdq").joinpath("sql", name).read_text(encoding="utf-8")


def create(db_path: str | Path) -> sqlite3.Connection:
    """Create a fresh warehouse (any previous file at the path is replaced: runs are idempotent)."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_sql("schema.sql"))
    conn.executescript(_sql("views.sql"))
    return conn


def period_dimension(periods: list[str]) -> pd.DataFrame:
    rows = []
    for p in periods:
        y, m = int(p[:4]), int(p[5:7])
        rows.append((p, y, m, fiscal_year(y, m), fiscal_quarter(m)))
    return pd.DataFrame(rows, columns=["period", "year", "month", "fiscal_year", "fiscal_quarter"])


def load_all(conn, *, counties, courts, periods, staging, fact, findings, trends, run) -> None:
    counties.to_sql("dim_county", conn, if_exists="append", index=False)
    courts.to_sql("dim_court", conn, if_exists="append", index=False)
    period_dimension(periods).to_sql("dim_period", conn, if_exists="append", index=False)
    staging.to_sql("staging_activity", conn, if_exists="append", index=False)
    fact.to_sql("fact_court_activity", conn, if_exists="append", index=False)
    f = findings.copy()
    f["row_id"] = f["row_id"].astype("Int64")
    f.to_sql("dq_findings", conn, if_exists="append", index=False)
    trends.to_sql("analytics_pending_trend", conn, if_exists="append", index=False)
    pd.DataFrame([run]).to_sql("etl_run", conn, if_exists="append", index=False)
    conn.commit()


def open_readonly(db_path: str | Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)


def query(conn, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, conn, params=params)
