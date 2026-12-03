"""Statistical diagnostics: robust volume anomalies and backlog-trend testing.

* Volume anomalies use a median/MAD robust z-score on log(1+filings) per court x case-type
  series, plus a practical-significance floor so tiny courts do not generate noise.
* Backlog trends use the Mann-Kendall test with Hamed-Rao autocorrelation correction and a Theil-Sen slope on each court's
  monthly pending caseload, with Benjamini-Hochberg false-discovery-rate control across all courts.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import COURT_CASE_TYPES, month_index
from .validate import FINDING_COLUMNS, WARNING, empty_findings


def robust_z(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826
    if mad == 0:
        mad = np.mean(np.abs(x - med)) * 1.2533  # mean-absolute-deviation fallback
    if mad == 0:
        return np.zeros_like(x)
    return (x - med) / mad


def volume_findings(
    clean: pd.DataFrame,
    z_threshold: float = 5.0,
    min_months: int = 12,
    min_abs_change: float = 20.0,
    zero_min_median: float = 20.0,
) -> pd.DataFrame:
    rows = []
    for (court_id, case_type), g in clean.groupby(["court_id", "case_type"], sort=False):
        if len(g) < min_months:
            continue
        added = g["added"].to_numpy(float)
        med = float(np.median(added))
        z = robust_z(np.log1p(added))
        zero = (
            (g["added"].to_numpy() == 0)
            & (g["disposed"].to_numpy() == 0)
            & (med >= zero_min_median)
        )
        big = (
            (np.abs(added - med) >= max(min_abs_change, 0.5 * med))
            & (np.abs(z) > z_threshold)
            & ~zero
        )
        for pos in np.flatnonzero(zero | big):
            r = g.iloc[pos]
            if zero[pos]:
                rule, msg = "DQ102", f"all-zero report; series median filings {med:.0f}"
            else:
                rule, msg = (
                    "DQ101",
                    f"filings {added[pos]:.0f} vs series median {med:.0f} (robust z {z[pos]:+.1f})",
                )
            rows.append(
                (rule, WARNING, r["row_id"], r["county_id"], court_id, case_type, r["period"], msg)
            )
    if not rows:
        return empty_findings()
    return pd.DataFrame(rows, columns=FINDING_COLUMNS)


def mann_kendall(y) -> dict:
    """Mann-Kendall trend test (two-sided, tie-corrected) and Theil-Sen slope per step."""
    y = np.asarray(y, dtype=float)
    n = len(y)
    diffs = y[None, :] - y[:, None]
    iu = np.triu_indices(n, k=1)
    s = float(np.sign(diffs[iu]).sum())
    _, counts = np.unique(y, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - np.sum(counts * (counts - 1) * (2 * counts + 5))) / 18.0
    if var <= 0 or s == 0:
        z = 0.0
    else:
        z = (s - np.sign(s)) / math.sqrt(var)
    p = math.erfc(abs(z) / math.sqrt(2))
    steps = (iu[1] - iu[0]).astype(float)
    slope = float(np.median(diffs[iu] / steps))
    return {"s": s, "z": float(z), "p": float(p), "slope": slope}


def mann_kendall_hr(y) -> dict:
    """Mann-Kendall trend test with the Hamed-Rao (1998) autocorrelation-corrected variance.

    Plain Mann-Kendall assumes independent observations. Pending caseload is a stock with
    strong autocorrelation, which makes the plain test flag spurious trends. Hamed-Rao inflates
    the variance using the significant autocorrelations of the detrended ranks. In simulation
    (36 monthly points, AR(1) noise, tests/test_anomaly.py) it is better calibrated than the plain
    test but still optimistic when autocorrelation is strong, so the pipeline also requires a
    practical-significance floor on the growth rate and controls false discoveries across courts.
    """
    y = np.asarray(y, dtype=float)
    n = len(y)
    base = mann_kendall(y)
    detr = y - base["slope"] * np.arange(n, dtype=float)
    ranks = np.argsort(np.argsort(detr)).astype(float)
    r = ranks - ranks.mean()
    denom = float(np.sum(r**2))
    corr = 0.0
    if denom > 0 and n > 3:
        for k in range(1, n - 1):
            rho = float(np.sum(r[k:] * r[:-k]) / denom)
            if abs(rho) > 1.96 / math.sqrt(n):
                corr += (n - k) * (n - k - 1) * (n - k - 2) * rho
    factor = max(1.0, 1 + 2 / (n * (n - 1) * (n - 2)) * corr)
    _, counts = np.unique(y, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - np.sum(counts * (counts - 1) * (2 * counts + 5))) / 18.0
    var *= factor
    s = base["s"]
    z = 0.0 if var <= 0 or s == 0 else (s - np.sign(s)) / math.sqrt(var)
    return {
        "s": s,
        "z": float(z),
        "p": float(math.erfc(abs(z) / math.sqrt(2))),
        "slope": base["slope"],
        "variance_factor": float(factor),
    }


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(q, 1.0)
    return out


def pending_trends(
    clean: pd.DataFrame,
    courts: pd.DataFrame,
    window: int = 36,
    min_points: int = 24,
    q_threshold: float = 0.05,
    min_rel_slope: float = 0.01,
) -> pd.DataFrame:
    """Court-level pending-caseload trend. A court-month counts only if every expected case
    type reported it, so quarantined rows cannot masquerade as a falling backlog."""
    cols = [
        "court_id",
        "county_id",
        "court_type",
        "n_points",
        "first_pending",
        "last_pending",
        "slope_per_month",
        "rel_slope",
        "mk_z",
        "p_value",
        "q_value",
        "increasing",
    ]
    expected_n = courts.set_index("court_id")["court_type"].map(lambda t: len(COURT_CASE_TYPES[t]))
    agg = (
        clean.groupby(["court_id", "period"])
        .agg(pending=("pending_end", "sum"), n=("case_type", "nunique"))
        .reset_index()
    )
    agg = agg[agg["n"] == agg["court_id"].map(expected_n)]
    ref = courts.set_index("court_id")
    out = []
    for court_id, g in agg.groupby("court_id"):
        g = g.sort_values("period").tail(window)
        if len(g) < min_points:
            continue
        y = g["pending"].to_numpy(float)
        mk = mann_kendall_hr(y)
        mean = float(y.mean())
        rel = mk["slope"] / mean if mean > 0 else 0.0
        out.append(
            (
                court_id,
                ref.at[court_id, "county_id"],
                ref.at[court_id, "court_type"],
                len(g),
                y[0],
                y[-1],
                mk["slope"],
                rel,
                mk["z"],
                mk["p"],
            )
        )
    if not out:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(out, columns=cols[:10])
    df["q_value"] = benjamini_hochberg(df["p_value"].to_numpy())
    df["increasing"] = (
        (df["q_value"] < q_threshold)
        & (df["slope_per_month"] > 0)
        & (df["rel_slope"] >= min_rel_slope)
    ).astype(int)
    return df[cols]


# kept for explicit imports in tests
__all__ = [
    "robust_z",
    "volume_findings",
    "mann_kendall",
    "mann_kendall_hr",
    "benjamini_hochberg",
    "pending_trends",
    "month_index",
]
