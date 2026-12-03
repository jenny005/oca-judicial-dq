# Judicial Data Quality and Intelligent Reporting System

*Trustworthy judicial analytics through automated data quality, reproducibility, and CI/CD.*

A proof of concept for the kind of problem the Texas Office of Court Administration (OCA) documents
in its Data Quality and Assistance Program: inconsistent county reporting, missing or incomplete
court reports, and the need to verify data for completeness and mathematical accuracy before
publication.

> **Data note.** The bundled demo runs on **synthetic** data with defects injected at known
> locations, so every data-quality rule can be tested like code. It is not Texas court data. Real
> public OCA aggregates plug in through `data/incoming/` (see [Using real OCA data](#using-real-oca-data)).
> This project is independent and is not affiliated with or endorsed by OCA.

## What it does

```mermaid
flowchart LR
    A[CSV / Excel court<br/>activity reports] --> B[Ingest +<br/>schema standardisation]
    B --> C{Data quality engine<br/>9 rules, versioned}
    C -- critical --> Q[Quarantine +<br/>exception report]
    C -- pass --> W[(SQLite warehouse<br/>star schema)]
    W --> S[Statistics:<br/>robust anomalies,<br/>backlog trends]
    S --> G{Publication gate}
    G -- pass --> R[HTML dashboard +<br/>Power BI exports]
    W --> AI[Source-grounded<br/>assistant]
    Q --> N[Issue / review queue]
```

* **Ingest** maps header variants and formats from different case-management exports onto one schema
  and never drops a row silently.
* **Validate** with nine documented rules: schema/null, negatives, balance equation
  (`begin + added - disposed + adjustments = end`), month-to-month continuity, duplicates, reference
  integrity, missing reports, filing-volume anomalies, suspicious all-zero reports (`docs/RULES.md`).
* **Quarantine, don't delete.** Failing rows stay in `staging_activity` with their source-file row
  number, flagged `quarantined = 1`, and are excluded from every reported figure.
* **Analyse** with robust (median/MAD) anomaly detection and a Mann-Kendall backlog-trend test with
  autocorrelation correction and false-discovery-rate control across courts.
* **Gate publication.** `ojdq run --gate strict` exits 2 if too many records fail, which stops deployment.
* **Report** as a self-contained HTML dashboard and CSV star-schema exports for Power BI.
* **Ask questions** through an assistant that answers only from governed SQL, cites the run, rule-set
  version, query fingerprint and source rows, and rejects any narrative containing a number that is not
  in the retrieved facts.

## Two pipelines

| | Pipeline A: software CI/CD | Pipeline B: data pipeline |
|---|---|---|
| Question answered | Is the **code** reliable? | Is the **data** reliable? |
| Trigger | push / pull request / merge to `main` | weekday schedule, or a file landing in `data/incoming/` |
| Workflow | `ci.yml`, `cd.yml` | `data-pipeline.yml` |
| Gate | lint, tests (3 Python versions), coverage floor, gate self-test, Docker smoke test, approval before publish | strict data-quality gate; failure opens an issue and publishes nothing |

The CI **gate self-test** proves the gate works: it must block defective synthetic data (exit 2) and
admit clean synthetic data (exit 0). Details in [`docs/CICD.md`](docs/CICD.md).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
make test                  # 86 tests, coverage floor 85%
make demo                  # synthetic data -> warehouse -> site/index.html + out/powerbi/*.csv
ojdq ask "Which counties have incomplete monthly reports?"
ojdq ask "Which courts have experienced increasing pending caseloads over three years?"
ojdq ask "Generate a quarterly summary of judicial workload with citations to source data."
make serve                 # http://localhost:8080
```

Or with Docker: `docker compose up --build` and open <http://localhost:8080>.

## Setting up GitHub, workflows and Docker

See [docs/SETUP.md](docs/SETUP.md).

## Checking OCA's public annual court export

`ojdq annual --input EXPORT.csv --out out/annual` applies rules AN001 to AN008 (see `docs/RULES.md`) and writes
`annual_findings.csv`, `annual_summary.json` and `annual_report.md`. The findings file names courts, so keep it internal.

## Using real OCA data

OCA publishes aggregate court activity at
[txcourts.gov/statistics](https://www.txcourts.gov/statistics/annual-statistical-reports.aspx) and in
its [Trial Court Activity Database](https://card.txcourts.gov/ReportSelection.aspx). Public aggregates
only: never put case-level or personally identifiable data in this repository.

1. Download a file and place it in `data/incoming/`.
2. Create `data/reference/counties.csv` (`county_id, county_name, region`) and `courts.csv`
   (`court_id, county_id, court_type`) from OCA's published county, region and court lists.
3. Run `ojdq run --input data/incoming/<file> --ref-dir data/reference --label "OCA public data"`.
   If it stops on a schema error, add the real column headings to `HEADER_ALIASES` in `config.py`.
4. Confirm with OCA's reporting instructions: the balance-equation adjustment terms, the clearance
   rate definition, and the expected case types per court level (`docs/RULES.md`, "Assumptions").

**Not verified:** OCA's real export layouts were not available when this was built, so step 3 will
likely need small adapter changes. Treat the first real run as an integration exercise, not a result.

## Power BI

`out/powerbi/` contains `dim_county`, `dim_court`, `dim_period`, `fact_court_activity`, `dq_findings`,
`analytics_pending_trend`, `v_court_fy`, `v_quarter_type` as CSV. Relate `fact_court_activity.court_id`
to `dim_court`, `dim_court.county_id` to `dim_county`, and `fact_court_activity.period` to `dim_period`.
A `.pbix` file is not included because it cannot be built without Power BI Desktop.

## AI assistant

`ojdq ask` answers four governed question types deterministically. Add `--llm` (with
`pip install ".[llm]"` and `ANTHROPIC_API_KEY`) to have Claude rephrase the answer. The model only
sees aggregate facts, and its output is rejected, falling back to the deterministic text, if it
contains any number not present in those facts. The assistant never makes or comments on judicial
decisions. The LLM path is optional and is not exercised in CI.

## Limitations

* Synthetic data demonstrates mechanics, not findings. Defect-detection rates in the tests are
  measured against defects this project injected, so they describe the rules, not real-world accuracy.
* Backlog-trend p-values are optimistic when pending caseload is strongly autocorrelated (36 monthly
  points). Hamed-Rao correction helps; the practical-significance floor and analyst review are the
  real safeguard. Flags are leads, not conclusions.
* The Dockerfile, `docker-compose.yml` and GitHub workflows were written and syntax-checked but not run
  on GitHub or Docker in the environment where they were authored; the commands they run were run directly.
* Action versions (`actions/checkout@v4` etc.) are pinned to major versions; Dependabot keeps them current.

## Layout

```
src/ojdq/      config, ingest, validate, anomaly, warehouse, pipeline, report, assistant, grounding, synth, cli
src/ojdq/sql/  schema.sql (star schema), views.sql (clearance, quarterly, missing-report views)
tests/         unit, integration, defect-detection (ground truth), assistant guardrails, repo hygiene
.github/       ci.yml, cd.yml, data-pipeline.yml, dependabot.yml
docs/          RULES.md, CICD.md, INTERVIEW.md
```
