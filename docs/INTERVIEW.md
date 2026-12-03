# Interview and outreach brief

## 60-second pitch

"OCA's Data Quality and Assistance Program deals with inconsistent county data entry, missing reports,
and verifying data for completeness and mathematical accuracy. I built a small prototype of that
workflow. It has two pipelines: CI/CD for the code, and a data pipeline for the data. Every reporting
rule is tested against defects I injected at known locations, a strict quality gate blocks publication
when records fail, and bad records are quarantined with their source row numbers instead of silently
dropped. The reporting assistant can only state numbers that came from governed queries."

## Three-minute demo script

1. **Repo and green CI** (30 s): show the workflow run, point at the gate self-test step.
2. **Terminal** (60 s): `ojdq run ... --gate strict` on the defective file exits 2; show the exception
   counts (balance errors, duplicates, missing reports). Run on the clean file: passes.
3. **Dashboard** (45 s): the banner says synthetic; the findings table; the missing-report counties;
   the rising-backlog table.
4. **Assistant** (45 s): ask for the quarterly summary, show the citations, then show the test where a
   made-up number is rejected.

## Honest answers to likely questions

* **"Is this real OCA data?"** The demo is synthetic so that rules can be tested against known defects.
  The ingest layer is built for OCA-style aggregate files; the first real run will need small adapter work.
* **"Why SQLite and Python, not our stack?"** To make it runnable in seconds. The logic is plain SQL and a
  CLI, so it ports to PostgreSQL or SQL Server and to Azure DevOps.
* **"How accurate is the anomaly detection?"** On synthetic defects the rules find all injected errors
  with no false alarms for the deterministic rules. That measures the rules, not real-world performance.
  Backlog flags are leads for analyst review; p-values are optimistic under strong autocorrelation, which
  I tested and documented.
* **"What would you do first at OCA?"** Learn the real reporting definitions (adjustment terms, clearance
  rate), then replace the assumed balance equation and reporting grid with OCA's.

## Questions to ask them

* Which fields cause the most rework in the data-quality program today?
* Is validation done at submission time, at publication time, or both?
* What tooling and environments (source control, CI, database) does the Data and Research Division use?

## Follow-up email (send after you have run the pipeline on at least one real public file)

Replace the bracketed items. Do not send until the demo works as described.

> Dear OCA Hiring Team,
>
> I am writing to follow up on my application for the Data Analyst III-IV position. While learning about
> the Data and Research Division, I became interested in the Data Quality and Assistance Program and
> built an independent proof of concept around it: automated validation of court activity reports
> (completeness, balance equations, duplicates), quarantine of failing records, statistical anomaly
> detection, a publication gate, and CI/CD that tests the validation rules themselves.
>
> It runs on synthetic data and on [describe the public OCA file used]. Repository and a three-minute
> walkthrough: [link]. I would welcome the chance to discuss how this experience could support OCA's data
> quality and reporting work.
>
> Best regards,
> Jing Zhan
