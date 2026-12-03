# CI/CD design

*CI/CD protects the code. The data pipeline protects the data. This repo does both, and keeps them separate.*

## Pipeline A: software delivery

```mermaid
flowchart LR
    PR[Pull request] --> L[lint<br/>ruff check + format]
    PR --> T[test x3 Python versions<br/>coverage floor 85%]
    L --> G[quality-gate self-test<br/>blocks dirty, admits clean]
    T --> G
    T --> D[docker build + smoke test]
    G --> M[merge to main]
    D --> M
    M --> B[build candidate report]
    B --> I[build + push staging image<br/>smoke test]
    I --> H{{human approval<br/>github-pages environment}}
    H --> P[publish site<br/>promote image to latest]
```

| Stage | File | What it proves |
|---|---|---|
| Lint, format | `ci.yml` / `lint` | Style and common bugs (ruff) |
| Tests | `ci.yml` / `test` | Unit tests per rule, defect-detection recall and precision on ground-truth synthetic data, assistant guardrails, doc/CI hygiene |
| Gate self-test | `ci.yml` / `quality-gate-selftest` | The strict gate exits 2 on defective data and 0 on clean data, end to end through the CLI |
| Container | `ci.yml` / `docker` | The image builds and runs |
| Staging | `cd.yml` / `image` | Immutable image `sha-<commit>` is pushed and smoke-tested |
| Production | `cd.yml` / `deploy`, `promote` | Publication waits for a human approver; only then does `latest` move |

Example: if someone loosens the balance-equation rule, `test_every_injected_defect_is_found_and_nothing_else`
fails and the merge is blocked, because the rule would no longer catch the known injected errors.

## Pipeline B: data reliability

`data-pipeline.yml` runs on weekdays and whenever a file lands in `data/incoming/`:
ingest, validate, quarantine, analyse, gate. If the gate fails it uploads the exception report and
audit log, opens an issue with the report, and fails the run. Nothing is published from a failed run.
Every run appends to `out/audit_log.jsonl` (run id, input SHA-256, rule-set version, code version,
row counts, gate result), giving lineage from any published figure back to a file and a code version.

## One-time repository settings (not configurable from code)

1. **Branch protection on `main`:** require pull requests and the status checks `lint`, `test`,
   `quality-gate-selftest`, `docker`.
2. **Environment `github-pages`:** add required reviewers (this is the human approval step) and
   enable Pages with source "GitHub Actions".
3. **Actions permissions:** allow workflows to create issues and publish packages (Settings, Actions, General).

## Demo versus real mode in CD

With no files in `data/incoming/`, `cd.yml` publishes a deliberately defect-laden **synthetic** run in
report-only mode so reviewers can see what the gate catches, and the page carries a synthetic-data banner.
With a real file present it runs the **strict** gate and publishes nothing if the gate fails.

## Portability

Nothing depends on GitHub, Azure or PostgreSQL. The pipeline is a CLI (`ojdq`) plus SQL, so the same
steps can run under Azure DevOps or any other runner, and the SQLite warehouse can be swapped for
PostgreSQL by changing `warehouse.py`. OCA's actual toolchain was not confirmed.
