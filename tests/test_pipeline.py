import json
import sqlite3

import pytest

from ojdq import cli, synth
from ojdq.pipeline import run_pipeline


@pytest.fixture(scope="module")
def dirty_run(tmp_path_factory, dirty):
    d = tmp_path_factory.mktemp("dirty")
    synth.write_dataset(dirty, d / "activity.csv", d / "ref")
    res = run_pipeline(
        input_path=d / "activity.csv",
        ref_dir=d / "ref",
        db_path=d / "out/db.sqlite",
        site_dir=d / "site",
        out_dir=d / "out",
        source_label="synthetic demo",
    )
    return d, res


def test_gate_fails_on_defective_data(dirty_run):
    _, res = dirty_run
    assert res.gate_status == "FAIL" and res.critical_share > 0


def test_nothing_is_silently_dropped(dirty_run):
    d, res = dirty_run
    con = sqlite3.connect(d / "out/db.sqlite")
    staging = con.execute("SELECT COUNT(*) FROM staging_activity").fetchone()[0]
    fact = con.execute("SELECT COUNT(*) FROM fact_court_activity").fetchone()[0]
    quarantined = con.execute(
        "SELECT COUNT(*) FROM staging_activity WHERE quarantined = 1"
    ).fetchone()[0]
    assert staging == res.rows_ingested and fact + quarantined == staging


def test_fact_table_satisfies_the_balance_equation(dirty_run):
    d, _ = dirty_run
    con = sqlite3.connect(d / "out/db.sqlite")
    bad = con.execute(
        "SELECT COUNT(*) FROM fact_court_activity "
        "WHERE pending_begin + added - disposed + adjustments <> pending_end OR added < 0"
    ).fetchone()[0]
    assert bad == 0


def test_outputs_and_audit_trail(dirty_run):
    d, res = dirty_run
    assert (d / "site/index.html").exists() and (d / "out/report.md").exists()
    assert (d / "out/powerbi/fact_court_activity.csv").exists()
    audit = [json.loads(line) for line in (d / "out/audit_log.jsonl").read_text().splitlines()]
    assert audit[-1]["run_id"] == res.run_id and len(audit[-1]["source_sha256"]) == 64


def test_synthetic_banner_is_always_shown(dirty_run):
    d, _ = dirty_run
    html = (d / "site/index.html").read_text()
    assert "Synthetic demonstration data" in html and "Publication gate: FAIL" in html


def test_clean_data_passes_the_gate(tmp_path, clean_ds):
    synth.write_dataset(clean_ds, tmp_path / "a.csv", tmp_path / "ref")
    res = run_pipeline(
        input_path=tmp_path / "a.csv",
        ref_dir=tmp_path / "ref",
        db_path=tmp_path / "o/db",
        site_dir=tmp_path / "s",
        out_dir=tmp_path / "o",
        source_label="synthetic clean",
    )
    assert res.gate_status == "PASS" and res.rows_quarantined == 0 and res.missing_reports == 0


def test_cli_strict_gate_exit_codes(tmp_path):
    args = [
        "--out",
        str(tmp_path / "a.csv"),
        "--ref-dir",
        str(tmp_path / "ref"),
        "--counties",
        "30",
    ]
    assert cli.main(["synth", *args, "--ledger", str(tmp_path / "l.csv")]) == 0
    run = [
        "run",
        "--input",
        str(tmp_path / "a.csv"),
        "--ref-dir",
        str(tmp_path / "ref"),
        "--db",
        str(tmp_path / "o/db"),
        "--site",
        str(tmp_path / "s"),
        "--out",
        str(tmp_path / "o"),
        "--label",
        "synthetic",
    ]
    assert cli.main([*run, "--gate", "strict"]) == cli.EXIT_GATE_FAILED
    assert cli.main([*run, "--gate", "report-only"]) == 0
    assert cli.main([*run, "--gate", "strict", "--max-critical-share", "0.5"]) == 0


def test_cli_clean_data_exit_zero(tmp_path):
    assert (
        cli.main(
            [
                "synth",
                "--out",
                str(tmp_path / "a.csv"),
                "--ref-dir",
                str(tmp_path / "ref"),
                "--counties",
                "30",
                "--no-defects",
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "run",
                "--input",
                str(tmp_path / "a.csv"),
                "--ref-dir",
                str(tmp_path / "ref"),
                "--db",
                str(tmp_path / "o/db"),
                "--site",
                str(tmp_path / "s"),
                "--out",
                str(tmp_path / "o"),
                "--label",
                "synthetic",
                "--gate",
                "strict",
            ]
        )
        == 0
    )


def test_cli_rules_lists_every_rule(capsys):
    from ojdq.validate import RULES

    assert cli.main(["rules"]) == 0
    out = capsys.readouterr().out
    assert all(rid in out for rid in RULES)
