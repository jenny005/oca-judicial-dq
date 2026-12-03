"""Source-grounded reporting assistant.

Retrieval is governed SQL over the validated warehouse (the "RAG" part is exact, auditable
queries rather than fuzzy vector search, because the facts here are structured statistics).
Every answer carries citations: the query fingerprint, the ETL run, the rule-set version, and
the source file row numbers behind it. Narrative text is number-grounded (see grounding.py).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import grounding, warehouse

Narrator = Callable[[str, dict, str], str]

SQL_MISSING = """
SELECT county_name, region, missing_court_months
FROM v_county_missing_reports
ORDER BY missing_court_months DESC, county_name
"""
SQL_TREND = """
SELECT court_id, county_id, court_type,
       ROUND(first_pending, 0) AS first_pending, ROUND(last_pending, 0) AS last_pending,
       ROUND(rel_slope * 100, 2) AS growth_pct_per_month, ROUND(q_value, 4) AS q_value
FROM analytics_pending_trend
WHERE increasing = 1
ORDER BY rel_slope DESC
"""
SQL_MATH = """
SELECT row_id, county_id, court_id, case_type, period, message
FROM dq_findings
WHERE rule_id = 'DQ004'
ORDER BY row_id
"""
SQL_QUARTER = """
SELECT court_type, filings, dispositions, ROUND(clearance_rate * 100, 1) AS clearance_pct
FROM v_quarter_type
WHERE fiscal_year = ? AND fiscal_quarter = ?
ORDER BY court_type
"""

INTENTS = [
    ("math_inconsistency", r"inconsisten|mathemat|arithmetic|balance|add up|accuracy"),
    ("incomplete_reports", r"incomplete|missing|\blate\b|not (?:report|submit)|unreported"),
    ("pending_trend", r"pending|backlog|increas|growing"),
    ("quarterly_summary", r"quarter|summar|workload"),
]
SUPPORTED = [
    "Which counties have incomplete monthly reports?",
    "Which courts have experienced increasing pending caseloads over three years?",
    "Which reporting records contain mathematical inconsistencies?",
    "Generate a quarterly summary of judicial workload with citations to source data.",
]


@dataclass
class Answer:
    question: str
    intent: str
    text: str
    table: pd.DataFrame
    sql: str
    citations: list[dict]
    facts: dict
    narration_rejected: list[str] = field(default_factory=list)

    def render(self, max_rows: int = 10) -> str:
        lines = [self.text, ""]
        if not self.table.empty:
            lines += [self.table.head(max_rows).to_string(index=False), ""]
        lines.append("Citations:")
        for c in self.citations:
            rows = f"; source rows {c['source_rows']}" if c.get("source_rows") else ""
            lines.append(
                f"  - {c['source']} [query {c['query_id']}] run {c['run_id']} "
                f"ruleset {c['ruleset']} file {c['source_file']}{rows}"
            )
        return "\n".join(lines)


class Assistant:
    def __init__(self, db_path: str | Path, narrator: Narrator | None = None):
        self.conn = warehouse.open_readonly(db_path)
        self.narrator = narrator
        self.run = warehouse.query(self.conn, "SELECT * FROM etl_run LIMIT 1").iloc[0].to_dict()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Assistant:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ public
    def ask(self, question: str) -> Answer:
        intent = self._classify(question)
        handler = getattr(self, f"_answer_{intent}", None)
        if handler is None:
            return self._unsupported(question)
        ans: Answer = handler(question)
        if self.narrator is not None:
            draft = ans.text
            candidate = self.narrator(question, ans.facts, draft)
            report = grounding.verify(candidate, ans.facts)
            if report.ok:
                ans.text = candidate
            else:
                ans.narration_rejected = report.ungrounded
        return ans

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _classify(question: str) -> str:
        q = question.lower()
        for name, pattern in INTENTS:
            if re.search(pattern, q):
                return name
        return "unsupported"

    def _cite(self, source: str, sql: str, rows: list[int] | None = None) -> dict:
        return {
            "source": source,
            "query_id": hashlib.sha1(" ".join(sql.split()).encode()).hexdigest()[:10],
            "run_id": self.run["run_id"],
            "ruleset": self.run["ruleset_version"],
            "source_file": self.run["source_file"],
            "source_rows": rows or [],
        }

    def _facts(self, table: pd.DataFrame, **summary) -> dict:
        return {
            "summary": summary,
            "rows": table.to_dict("records"),
            "run": {
                k: self.run[k]
                for k in ("rows_ingested", "rows_loaded", "rows_quarantined", "missing_reports")
            },
        }

    def _unsupported(self, question: str) -> Answer:
        text = (
            "I can only answer questions that map to governed queries. Try one of: "
            + " | ".join(SUPPORTED)
        )
        return Answer(question, "unsupported", text, pd.DataFrame(), "", [], {})

    # ---------------------------------------------------------------- handlers
    def _answer_incomplete_reports(self, question: str) -> Answer:
        t = warehouse.query(self.conn, SQL_MISSING)
        if t.empty:
            text = "No missing court reports were detected in this run."
            return Answer(
                question,
                "incomplete_reports",
                text,
                t,
                SQL_MISSING,
                [self._cite("dq_findings (DQ008)", SQL_MISSING)],
                self._facts(t, counties=0, missing=0),
            )
        total, n = int(t["missing_court_months"].sum()), len(t)
        top = ", ".join(
            f"{r.county_name} ({r.missing_court_months})" for r in t.head(3).itertuples()
        )
        text = (
            f"{n} counties have at least one court-month with no report received, "
            f"{total} court-months in total. Most affected: {top}."
        )
        return Answer(
            question,
            "incomplete_reports",
            text,
            t,
            SQL_MISSING,
            [self._cite("dq_findings (DQ008)", SQL_MISSING)],
            self._facts(t, counties=n, missing_court_months=total),
        )

    def _answer_pending_trend(self, question: str) -> Answer:
        t = warehouse.query(self.conn, SQL_TREND)
        tested = int(
            warehouse.query(self.conn, "SELECT COUNT(*) AS n FROM analytics_pending_trend")["n"][0]
        )
        if t.empty:
            text = f"None of the {tested} courts tested show a statistically significant, material rise in pending caseload."
        else:
            worst = t.iloc[0]
            text = (
                f"{len(t)} of {tested} courts show a statistically significant rise in pending caseload "
                f"(false-discovery-rate controlled). Fastest growth: {worst.court_id} at "
                f"{worst.growth_pct_per_month}% per month (pending {worst.first_pending:.0f} to {worst.last_pending:.0f})."
            )
        return Answer(
            question,
            "pending_trend",
            text,
            t,
            SQL_TREND,
            [self._cite("analytics_pending_trend", SQL_TREND)],
            self._facts(t, flagged=len(t), tested=tested),
        )

    def _answer_math_inconsistency(self, question: str) -> Answer:
        t = warehouse.query(self.conn, SQL_MATH)
        rows = [int(x) for x in t["row_id"].head(10)]
        if t.empty:
            text = "No records failed the balance equation (pending begin + added - disposed + adjustments = pending end)."
        else:
            text = (
                f"{len(t)} records fail the balance equation "
                f"(pending begin + added - disposed + adjustments = pending end). "
                f"They are quarantined from the reporting tables pending correction."
            )
        return Answer(
            question,
            "math_inconsistency",
            text,
            t,
            SQL_MATH,
            [self._cite("dq_findings (DQ004)", SQL_MATH, rows)],
            self._facts(t, failing_records=len(t)),
        )

    def _answer_quarterly_summary(self, question: str) -> Answer:
        fy_q = warehouse.query(
            self.conn,
            "SELECT fiscal_year, MAX(fiscal_quarter) AS q FROM v_quarter_type "
            "WHERE fiscal_year = (SELECT MAX(fiscal_year) FROM v_quarter_type) GROUP BY fiscal_year",
        )
        fy, q = int(fy_q["fiscal_year"][0]), int(fy_q["q"][0])
        m_fy, m_q = (
            re.search(r"fy\s?(\d{4})", question.lower()),
            re.search(r"\bq([1-4])\b", question.lower()),
        )
        fy = int(m_fy.group(1)) if m_fy else fy
        q = int(m_q.group(1)) if m_q else q
        t = warehouse.query(self.conn, SQL_QUARTER, (fy, q))
        if t.empty:
            text = f"No validated data is available for FY{fy} Q{q}."
            return Answer(
                question,
                "quarterly_summary",
                text,
                t,
                SQL_QUARTER,
                [self._cite("v_quarter_type", SQL_QUARTER)],
                self._facts(t, fiscal_year=fy, quarter=q),
            )
        filings, disp = int(t["filings"].sum()), int(t["dispositions"].sum())
        clearance = round(100 * disp / filings, 1) if filings else 0.0
        text = (
            f"FY{fy} Q{q}: {filings} cases filed and {disp} disposed statewide "
            f"(clearance rate {clearance}%), from validated records only."
        )
        return Answer(
            question,
            "quarterly_summary",
            text,
            t,
            SQL_QUARTER,
            [self._cite("v_quarter_type", SQL_QUARTER)],
            self._facts(
                t,
                fiscal_year=fy,
                quarter=q,
                filings=filings,
                dispositions=disp,
                clearance_pct=clearance,
            ),
        )
