"""Shared constants and calendar helpers.

The fiscal year follows the Texas judicial reporting calendar: September 1 - August 31
(confirmed on OCA's performance-measures page). FY2025 therefore runs 2024-09 .. 2025-08.
"""

from __future__ import annotations

RULESET_VERSION = "1.0.0"
FISCAL_YEAR_START_MONTH = 9

NUMERIC_COLUMNS = ["pending_begin", "added", "disposed", "adjustments", "pending_end"]
ID_COLUMNS = ["county_id", "court_id", "court_type", "case_type", "period"]
CANONICAL_COLUMNS = ID_COLUMNS + NUMERIC_COLUMNS
KEY_COLUMNS = ["court_id", "case_type", "period"]

# Which case types each court type is expected to report. Expected-report completeness
# (rule DQ008) is computed against this grid. Replace with OCA's real reporting matrix.
COURT_CASE_TYPES: dict[str, list[str]] = {
    "district": ["civil", "criminal", "family", "juvenile"],
    "statutory_county": ["civil", "criminal", "family"],
    "constitutional_county": ["civil", "criminal"],
}

# Header aliases: normalised header -> canonical column. This is the "schema standardisation"
# layer that absorbs differences between county case-management system exports.
HEADER_ALIASES: dict[str, str] = {
    "county": "county_id",
    "county_code": "county_id",
    "county_name": "county_id",
    "court": "court_id",
    "court_number": "court_id",
    "court_level": "court_type",
    "court_class": "court_type",
    "case_category": "case_type",
    "case_class": "case_type",
    "month": "period",
    "reporting_period": "period",
    "report_month": "period",
    "cases_pending_beginning": "pending_begin",
    "pending_beginning": "pending_begin",
    "beginning_pending": "pending_begin",
    "cases_pending_begin": "pending_begin",
    "cases_added": "added",
    "cases_filed": "added",
    "new_filings": "added",
    "filings": "added",
    "cases_disposed": "disposed",
    "disposed_cases": "disposed",
    "dispositions": "disposed",
    "adjustment": "adjustments",
    "other_adjustments": "adjustments",
    "cases_pending_end": "pending_end",
    "pending_ending": "pending_end",
    "ending_pending": "pending_end",
    "cases_pending_ending": "pending_end",
}

COURT_TYPE_ALIASES: dict[str, str] = {
    "district": "district",
    "district_court": "district",
    "statutory_county": "statutory_county",
    "statutory_county_court": "statutory_county",
    "county_court_at_law": "statutory_county",
    "constitutional_county": "constitutional_county",
    "constitutional_county_court": "constitutional_county",
    "county_court": "constitutional_county",
}


def fiscal_year(year: int, month: int) -> int:
    """Fiscal year a calendar month belongs to (Sep-Dec roll into the next FY)."""
    return year + 1 if month >= FISCAL_YEAR_START_MONTH else year


def fiscal_quarter(month: int) -> int:
    """1 = Sep-Nov, 2 = Dec-Feb, 3 = Mar-May, 4 = Jun-Aug."""
    return ((month - FISCAL_YEAR_START_MONTH) % 12) // 3 + 1


def month_index(period: str) -> int:
    """'YYYY-MM' -> months since year 0 (for gap arithmetic)."""
    y, m = period.split("-")
    return int(y) * 12 + int(m) - 1


def month_range(start: str, end: str) -> list[str]:
    """Inclusive list of 'YYYY-MM' strings."""
    out = []
    for idx in range(month_index(start), month_index(end) + 1):
        out.append(f"{idx // 12:04d}-{idx % 12 + 1:02d}")
    return out
