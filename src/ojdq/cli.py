"""Command line: ojdq synth | run | annual | ask | rules."""

from __future__ import annotations

import argparse
import json
import sys

from . import synth
from .assistant import Assistant
from .pipeline import run_pipeline
from .validate import RULES

EXIT_GATE_FAILED = 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ojdq", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("synth", help="generate SYNTHETIC test data with injected defects")
    s.add_argument("--out", default="data/raw/activity.csv")
    s.add_argument("--ref-dir", default="data/reference")
    s.add_argument("--ledger", default="data/raw/ledger.csv")
    s.add_argument("--counties", type=int, default=254)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--no-defects", action="store_true")

    r = sub.add_parser("run", help="run the full pipeline")
    r.add_argument("--input", required=True)
    r.add_argument("--ref-dir", default="data/reference")
    r.add_argument("--db", default="out/ojdq.db")
    r.add_argument("--site", default="site")
    r.add_argument("--out", default="out")
    r.add_argument(
        "--label", default="unlabelled", help="include the word 'synthetic' for demo data"
    )
    r.add_argument("--gate", choices=["strict", "report-only"], default="strict")
    r.add_argument("--max-critical-share", type=float, default=0.0)
    r.add_argument("--expect-start")
    r.add_argument("--expect-end")

    a = sub.add_parser("ask", help="ask the source-grounded assistant")
    a.add_argument("question")
    a.add_argument("--db", default="out/ojdq.db")
    a.add_argument(
        "--llm", action="store_true", help="narrate with Claude (needs ANTHROPIC_API_KEY)"
    )

    n = sub.add_parser("annual", help="check OCA's public annual court performance export")
    n.add_argument("--input", required=True)
    n.add_argument("--out", default="out/annual")
    n.add_argument("--gate", choices=["strict", "report-only"], default="report-only")

    sub.add_parser("rules", help="list validation rules")
    return p


def _run_annual(args) -> int:
    from pathlib import Path

    from . import annual

    df = annual.read_export(args.input)
    findings = annual.check_export(df)
    summary = annual.summarize(df, findings)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    findings.to_csv(out / "annual_findings.csv", index=False)
    (out / "annual_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out / "annual_report.md").write_text(
        annual.render_markdown(summary, findings, Path(args.input).name), encoding="utf-8"
    )
    print(
        f"annual export: {summary['rows']:,} rows, {len(findings):,} findings "
        f"({summary['rows_with_critical_finding']:,} rows with a critical finding)"
    )
    if args.gate == "strict" and summary["rows_with_critical_finding"]:
        print("Publication gate FAILED: critical findings in the annual export.", file=sys.stderr)
        return EXIT_GATE_FAILED
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "synth":
        ds = synth.make_dataset(
            n_counties=args.counties, seed=args.seed, defects=not args.no_defects
        )
        synth.write_dataset(ds, args.out, args.ref_dir, None if args.no_defects else args.ledger)
        print(f"wrote {len(ds.activity):,} SYNTHETIC rows to {args.out}")
        return 0
    if args.cmd == "run":
        res = run_pipeline(
            input_path=args.input,
            ref_dir=args.ref_dir,
            db_path=args.db,
            site_dir=args.site,
            out_dir=args.out,
            source_label=args.label,
            max_critical_share=args.max_critical_share,
            expected_start=args.expect_start,
            expected_end=args.expect_end,
        )
        print(
            f"run {res.run_id}: ingested {res.rows_ingested:,}, loaded {res.rows_loaded:,}, "
            f"quarantined {res.rows_quarantined:,}, missing reports {res.missing_reports:,}; "
            f"critical share {res.critical_share:.4f} -> gate {res.gate_status}"
        )
        if args.gate == "strict" and res.gate_status == "FAIL":
            print(
                "Publication gate FAILED: resolve critical findings before publishing.",
                file=sys.stderr,
            )
            return EXIT_GATE_FAILED
        return 0
    if args.cmd == "annual":
        return _run_annual(args)
    if args.cmd == "ask":
        narrator = None
        if args.llm:
            from .llm import anthropic_narrator

            narrator = anthropic_narrator()
        with Assistant(args.db, narrator) as assistant:
            print(assistant.ask(args.question).render())
        return 0
    if args.cmd == "rules":
        for r in RULES.values():
            print(f"{r.rule_id}  {r.severity:<8} {r.name}: {r.description}")
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
