# Validation rule catalogue (rule set 1.0.0)

Rules are code (`src/ojdq/validate.py`, `src/ojdq/anomaly.py`) and are versioned. A test fails the
build if a rule exists in code but not in this table.

| Rule | Severity | Handling | Check |
|---|---|---|---|
| DQ002 | critical | quarantine row | A required value is empty, non-numeric, or not a whole number |
| DQ003 | critical | quarantine row | `pending_begin`, `added`, `disposed` or `pending_end` is negative |
| DQ004 | critical | quarantine row | `pending_begin + added - disposed + adjustments` must equal `pending_end` |
| DQ005 | warning | flag for review | `pending_begin` must equal the previous month's `pending_end` |
| DQ006 | critical | quarantine extras | Same court + case type + month appears twice (first occurrence kept) |
| DQ007 | critical | quarantine row | County, court, court type or case type is not in the reference data |
| DQ008 | critical | alert (no row to quarantine) | An expected court + case type + month report was never received |
| DQ101 | warning | flag for review | Monthly filings deviate sharply from the series' robust baseline (median/MAD z > 5 and a material absolute change) |
| DQ102 | warning | flag for review | All-zero activity from a court whose normal volume is substantial |

**Quarantine** means the row stays in `staging_activity` (nothing is silently dropped), is marked
`quarantined = 1`, is excluded from `fact_court_activity` and from every report figure, and is listed
in `dq_findings` with its source-file row number so it can be corrected and resubmitted.

## Publication gate

`critical_share = (quarantined rows + missing expected reports) / (rows ingested + missing expected reports)`.
The gate **fails** when `critical_share` exceeds `--max-critical-share` (default `0.0`, i.e. strict).
`ojdq run --gate strict` then exits with code 2, which stops the deploy workflow.

## Assumptions to confirm with OCA before relying on the numbers

1. The balance equation uses a single `adjustments` column. OCA's real report definitions may separate
   transfers in/out, reopened cases, and other adjustments. Replace the formula in `check_balance`.
2. Clearance rate is defined here as dispositions / filings (NCSC CourTools convention).
3. The expected reporting grid (`COURT_CASE_TYPES` in `config.py`) is illustrative.
4. Fiscal year is September 1 - August 31 (confirmed on OCA's performance-measures page).

## Statistical methods

* Volume anomalies: robust z-score of log(1 + filings) using median and MAD, per court x case-type
  series, with an absolute-change floor so very small courts do not generate noise.
* Backlog trends: Mann-Kendall test with the Hamed-Rao (1998) autocorrelation correction on each
  court's monthly pending caseload, Theil-Sen slope, Benjamini-Hochberg false-discovery-rate control
  (5%) across all courts, and a practical-significance floor (growth of at least 1% of mean caseload
  per month). Pending caseload is an autocorrelated stock, which inflates false positives under the
  plain test. Simulation (`tests/test_anomaly.py`) shows the correction helps but p-values remain
  optimistic at 36 points under strong autocorrelation, so the practical-significance floor is the
  main guard and results are screening leads, not proof. (Trend-free pre-whitening was tried and
  performed worse than the plain test on short series, so it was not used.)
* Flags are leads for analyst review, not conclusions about any court.


## Annual export rules (ruleset annual-1.0.0)

Used by `ojdq annual --input <export>` on OCA's public annual court performance-measures export
(one row per court per fiscal year). These rules were written after inspecting a real FY2025 export.

| Rule | Severity | Check |
|---|---|---|
| AN001 | critical | `Added` or `Disposed` is blank |
| AN002 | critical | `Total incoming` must equal `added + reactivated + transfers in`, and `total outgoing` must equal `disposed + placed on inactive + transfers out` |
| AN003 | warning | Reported clearance rate differs from outgoing / incoming recomputed from the components (blank components count as 0) |
| AN004 | warning | Court name has a wrong ordinal suffix (61th), a typo ("Distict"), or a doubled ordinal |
| AN005 | warning | The same court name appears more than once in a region (multi-county courts may legitimately do this) |
| AN006 | warning | A date is a spreadsheet serial number, or the judge assumed the role before the court was created |
| AN007 | warning | Clearance rate >= 200% or <= 50% on at least 50 incoming cases |
| AN008 | warning | `Added` and `Disposed` are both zero |
