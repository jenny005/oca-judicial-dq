-- Judicial data model (SQLite dialect; star schema around fact_court_activity).
-- Grain of the fact table: one court x case type x calendar month.

CREATE TABLE etl_run (
    run_id            TEXT PRIMARY KEY,
    started_utc       TEXT NOT NULL,
    source_label      TEXT NOT NULL,
    source_file       TEXT NOT NULL,
    source_sha256     TEXT NOT NULL,
    ruleset_version   TEXT NOT NULL,
    code_version      TEXT NOT NULL,
    rows_ingested     INTEGER NOT NULL,
    rows_loaded       INTEGER NOT NULL,
    rows_quarantined  INTEGER NOT NULL,
    missing_reports   INTEGER NOT NULL,
    critical_findings INTEGER NOT NULL,
    warning_findings  INTEGER NOT NULL,
    critical_share    REAL    NOT NULL,
    gate_threshold    REAL    NOT NULL,
    gate_status       TEXT    NOT NULL CHECK (gate_status IN ('PASS', 'FAIL'))
);

CREATE TABLE dim_county (
    county_id   TEXT PRIMARY KEY,
    county_name TEXT NOT NULL,
    region      INTEGER NOT NULL
);

CREATE TABLE dim_court (
    court_id   TEXT PRIMARY KEY,
    county_id  TEXT NOT NULL REFERENCES dim_county (county_id),
    court_type TEXT NOT NULL
);

CREATE TABLE dim_period (
    period         TEXT PRIMARY KEY,   -- 'YYYY-MM'
    year           INTEGER NOT NULL,
    month          INTEGER NOT NULL,
    fiscal_year    INTEGER NOT NULL,
    fiscal_quarter INTEGER NOT NULL
);

-- Everything received, including rows later quarantined. Nothing is silently dropped.
CREATE TABLE staging_activity (
    row_id        INTEGER PRIMARY KEY,   -- 1-based data-row number in the source file
    county_id     TEXT,
    court_id      TEXT,
    court_type    TEXT,
    case_type     TEXT,
    period        TEXT,
    pending_begin REAL,
    added         REAL,
    disposed      REAL,
    adjustments   REAL,
    pending_end   REAL,
    quarantined   INTEGER NOT NULL DEFAULT 0
);

-- Only rows that passed every critical rule.
CREATE TABLE fact_court_activity (
    row_id        INTEGER PRIMARY KEY REFERENCES staging_activity (row_id),
    court_id      TEXT NOT NULL REFERENCES dim_court (court_id),
    case_type     TEXT NOT NULL,
    period        TEXT NOT NULL REFERENCES dim_period (period),
    pending_begin INTEGER NOT NULL,
    added         INTEGER NOT NULL,
    disposed      INTEGER NOT NULL,
    adjustments   INTEGER NOT NULL,
    pending_end   INTEGER NOT NULL,
    UNIQUE (court_id, case_type, period)
);

CREATE TABLE dq_findings (
    finding_id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id    TEXT NOT NULL,
    severity   TEXT NOT NULL CHECK (severity IN ('critical', 'warning')),
    row_id     INTEGER,               -- NULL for "report never received"
    county_id  TEXT,
    court_id   TEXT,
    case_type  TEXT,
    period     TEXT,
    message    TEXT NOT NULL
);

CREATE TABLE analytics_pending_trend (
    court_id        TEXT PRIMARY KEY,
    county_id       TEXT,
    court_type      TEXT,
    n_points        INTEGER,
    first_pending   REAL,
    last_pending    REAL,
    slope_per_month REAL,
    rel_slope       REAL,
    mk_z            REAL,
    p_value         REAL,
    q_value         REAL,
    increasing      INTEGER NOT NULL
);

CREATE INDEX ix_findings_rule ON dq_findings (rule_id);
CREATE INDEX ix_findings_county ON dq_findings (county_id);
CREATE INDEX ix_fact_period ON fact_court_activity (period);
