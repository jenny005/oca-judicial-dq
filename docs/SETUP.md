# Setup guide: GitHub, workflows and Docker

Nothing in this guide has been run on GitHub yet (see "Not verified" in the README). Expect to fix
small things on the first run, and read the failing step's log before changing anything.

## 0. What goes where

The repository root must be the folder that contains `pyproject.toml`, `src/`, `tests/` and the hidden
`.github/` folder. GitHub only runs workflows found in `<repo root>/.github/workflows/`. If you unzip
and push the parent folder, no workflow will run.

| Item | Where it lives |
|---|---|
| CI (lint, tests, gate self-test, Docker build) | `.github/workflows/ci.yml` |
| CD (candidate report, staging image, approval, publish) | `.github/workflows/cd.yml` |
| Data pipeline (weekday schedule + new file in `data/incoming/`) | `.github/workflows/data-pipeline.yml` |
| Dependency updates | `.github/dependabot.yml` |
| Public data files you download | `data/incoming/` (see section 6) |
| Reference lists (counties, courts) | `data/reference/counties.csv`, `courts.csv` |

## 1. Try it locally first

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
make test              # or: pytest --cov     (expect: all tests pass, coverage above 85%)
ruff check . && ruff format --check .
make demo              # synthetic data -> site/index.html
```

If this does not pass on your machine, it will not pass on GitHub either.

## 2. Create the repository and push

1. On github.com: New repository, name `oca-judicial-dq`. Choose **Public** unless you have a paid plan
   (see section 8). Do **not** tick "Add a README" or ".gitignore": the project already has them.
2. In the project folder:

```bash
git init -b main
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/<your-user>/oca-judicial-dq.git
git push -u origin main
```

If git asks for a password, GitHub no longer accepts account passwords for pushes. Use the GitHub CLI
(`gh auth login`) or a personal access token.

## 3. Watch the first CI run

Open the repository, then the **Actions** tab. Pushing to `main` starts **CI** and **CD**.

* CI jobs: `lint`, `test` (three Python versions), `quality-gate-selftest`, `docker`.
* A red job: click it, open the failed step, read the last lines. Fix, commit, push.
* The CD run will stop at `deploy` (waiting for approval) or fail at `deploy` if Pages is not enabled yet.
  Do section 4 first, then re-run it (Actions, the run, "Re-run all jobs").

## 4. Repository settings

All under **Settings**:

1. **Pages**: Build and deployment, Source = **GitHub Actions**.
2. **Environments**: open `github-pages` (it appears after the first deploy attempt; create it if missing).
   Under "Required reviewers" add yourself. This is the human approval step: the `deploy` job waits
   until a reviewer clicks "Review deployments" on the workflow run.
3. **Branches** (or **Rules**): protect `main`. Require a pull request and require the status checks
   `lint`, `test (3.10)`, `test (3.12)`, `test (3.13)`, `quality-gate-selftest` and `docker`.
   Checks only appear in the picker after they have run once.
4. **Actions, General**: the workflows ask for the permissions they need (`packages: write`,
   `pages: write`, `issues: write`). If your account or organisation restricts workflow permissions,
   loosen "Workflow permissions" until the jobs pass.
5. **Code security**: enable Dependabot alerts; `dependabot.yml` is already included.

From now on, work on a branch and open a pull request. CI must pass before merge; merging to `main`
starts CD.

## 5. Docker

You do not need to configure Docker on GitHub. The workflows use the Docker that is already on the
GitHub runners.

* **CI** builds the image and runs `ojdq rules` inside it (smoke test).
* **CD** builds an image, pushes it to GitHub Container Registry as
  `ghcr.io/<your-user>/oca-judicial-dq:sha-<commit>`, smoke-tests it, and after the approval moves the
  `latest` tag to that image. It logs in with the built-in `GITHUB_TOKEN`; there is nothing to create.
* The first pushed image is **private**. See it under the repository's **Packages**. To make it public,
  open the package, Package settings, change visibility.

Optional, on your own computer (install Docker Desktop first; on Windows it needs WSL 2):

```bash
docker build -t ojdq .
docker run --rm ojdq rules
docker compose up --build        # synthetic demo, then open http://localhost:8080
```

## 6. The data pipeline and real data

`data-pipeline.yml` runs on weekdays at 11:17 UTC, on **Run workflow** (Actions tab), and when a file
changes under `data/incoming/`. With no file there it just logs "nothing to validate".

Things to know before using real files:

* `.gitignore` excludes `data/incoming/*` on purpose. To let a public file be committed, either
  remove those two lines or force-add the file: `git add -f data/incoming/<file>`.
* The workflow runs `ojdq run`, which expects the **monthly** layout. OCA's public annual court export
  needs `ojdq annual`. Until a step is added, run it locally:
  `ojdq annual --input data/incoming/EXPORT.csv --out out/annual`.
  To automate it, add this step after "Find new data" in `data-pipeline.yml` and point the gate at its
  exit code the same way the existing step does:

```yaml
      - name: Check annual court export
        if: steps.find.outputs.found == 'true'
        run: ojdq annual --input "${{ steps.find.outputs.file }}" --out out/annual --gate report-only
```

* If the annual export is in `data/incoming/`, the existing strict step will also try to read it with `ojdq run` and fail
  (annual columns are not the monthly columns). Keep annual files elsewhere, or use `ojdq annual` locally.
* Commit only public, aggregate data. Do not commit `annual_findings.csv`: it names courts, and OCA's
  data quality reviews are described as confidential.
* Scheduled workflows run only from the default branch, and GitHub may pause them in a public repository
  after about 60 days without activity.

## 7. Order of work for a first afternoon

1. Local: `make test`, `make demo`.
2. Create the repo, push, watch CI go green.
3. Enable Pages and the approval environment; re-run CD; approve; open the published page.
4. Protect `main`.
5. Optional: Docker Desktop and `docker compose up --build`.
6. Run `ojdq annual` locally on a real public export.

## 8. Plans and limits to check

Features such as required reviewers on environments, branch protection and Pages can depend on whether
the repository is public or private and on your GitHub plan. Check GitHub's current documentation for
your plan before relying on them. A public repository is the simplest choice for this project because
everything in it is synthetic or public aggregate data.

The CD workflow publishes a **synthetic demo** page when `data/incoming/` is empty. That page is labelled
synthetic, but it is publicly reachable once Pages is on.
