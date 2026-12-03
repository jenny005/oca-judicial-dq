"""End-to-end orchestration: ingest -> validate -> quarantine -> load -> analyse -> report -> gate."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import anomaly, ingest, report, validate, warehouse
from .config import RULESET_VERSION, month_range


@dataclass
class RunResult:
    run_id: str
    gate_status: str
    rows_ingested: int
    rows_loaded: int
    rows_quarantined: int
    missing_reports: int
    critical_findings: int
    warning_findings: int
    critical_share: float
    db_path: Path
    site_dir: Path
    out_dir: Path


def code_version() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha[:8]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=8", "HEAD"], capture_output=True, text=True, timeout=5
        )
        return out.stdout.strip() or "dev"
    except (OSError, subprocess.SubprocessError):
        return "dev"


def read_reference(ref_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    counties = pd.read_csv(ref_dir / "counties.csv", dtype=str)
    counties["region"] = counties["region"].astype(int)
    courts = pd.read_csv(ref_dir / "courts.csv", dtype=str)
    return counties, courts


def run_pipeline(
    *,
    input_path: str | Path,
    ref_dir: str | Path,
    db_path: str | Path = "out/ojdq.db",
    site_dir: str | Path = "site",
    out_dir: str | Path = "out",
    source_label: str = "unlabelled",
    max_critical_share: float = 0.0,
    expected_start: str | None = None,
    expected_end: str | None = None,
) -> RunResult:
    input_path, ref_dir = Path(input_path), Path(ref_dir)
    db_path, site_dir, out_dir = Path(db_path), Path(site_dir), Path(out_dir)
    started = datetime.now(timezone.utc)

    counties, courts = read_reference(ref_dir)
    raw = ingest.read_raw(input_path)
    staging, _ = ingest.standardize(raw, source_file=input_path.name)
    staging = ingest.resolve_county_ids(staging, counties)

    findings = validate.validate(staging, counties, courts, expected_start, expected_end)
    quarantined = validate.critical_row_ids(findings)
    staging["quarantined"] = staging["row_id"].isin(quarantined).astype(int)
    clean = staging[staging["quarantined"] == 0]

    findings = pd.concat([findings, anomaly.volume_findings(clean)], ignore_index=True)
    trends = anomaly.pending_trends(clean, courts)

    n_missing = int((findings["rule_id"] == "DQ008").sum())
    n_crit = int((findings["severity"] == validate.CRITICAL).sum())
    n_warn = int((findings["severity"] == validate.WARNING).sum())
    share = (len(quarantined) + n_missing) / max(len(staging) + n_missing, 1)
    gate = "PASS" if share <= max_critical_share else "FAIL"

    sha = ingest.sha256_file(input_path)
    run_id = f"{started:%Y%m%dT%H%M%SZ}-{sha[:8]}"
    p_min, p_max = staging["period"].dropna().min(), staging["period"].dropna().max()
    periods = month_range(expected_start or p_min, expected_end or p_max)
    run = {
        "run_id": run_id,
        "started_utc": started.isoformat(),
        "source_label": source_label,
        "source_file": input_path.name,
        "source_sha256": sha,
        "ruleset_version": RULESET_VERSION,
        "code_version": code_version(),
        "rows_ingested": len(staging),
        "rows_loaded": len(clean),
        "rows_quarantined": len(quarantined),
        "missing_reports": n_missing,
        "critical_findings": n_crit,
        "warning_findings": n_warn,
        "critical_share": round(share, 6),
        "gate_threshold": max_critical_share,
        "gate_status": gate,
    }

    fact = clean[["row_id", "court_id", "case_type", "period"]].copy()
    for col in ("pending_begin", "added", "disposed", "adjustments", "pending_end"):
        fact[col] = clean[col].astype("int64")
    stage_cols = [
        "row_id",
        "county_id",
        "court_id",
        "court_type",
        "case_type",
        "period",
        "pending_begin",
        "added",
        "disposed",
        "adjustments",
        "pending_end",
        "quarantined",
    ]

    conn = warehouse.create(db_path)
    try:
        warehouse.load_all(
            conn,
            counties=counties,
            courts=courts,
            periods=periods,
            staging=staging[stage_cols],
            fact=fact,
            findings=findings,
            trends=trends,
            run=run,
        )
        report.build_report(conn, site_dir, out_dir)
    finally:
        conn.close()

    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "audit_log.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(run) + "\n")

    return RunResult(
        run_id,
        gate,
        len(staging),
        len(clean),
        len(quarantined),
        n_missing,
        n_crit,
        n_warn,
        share,
        db_path,
        site_dir,
        out_dir,
    )
