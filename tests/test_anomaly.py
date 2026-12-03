import numpy as np
import pytest

from conftest import keys  # noqa: F401  (shared helper import keeps fixtures discoverable)
from ojdq import anomaly, ingest, validate


def test_robust_z_flags_outlier_and_handles_constant():
    x = np.array([10.0] * 20 + [100.0])
    z = anomaly.robust_z(x)
    assert z[-1] > 5 and abs(z[0]) < 1
    assert not anomaly.robust_z(np.ones(10)).any()


def test_mann_kendall_detects_trend_and_ignores_flat():
    t = np.arange(36.0)
    up = anomaly.mann_kendall(2 * t + np.random.default_rng(0).normal(0, 2, 36))
    assert up["p"] < 0.001 and up["slope"] == pytest.approx(2, abs=0.3)
    flat = anomaly.mann_kendall(np.random.default_rng(1).normal(0, 1, 36))
    assert flat["p"] > 0.05
    assert anomaly.mann_kendall(np.ones(30))["p"] == 1.0


def _ar1(rng, phi, n=36, burn=50):
    e = rng.normal(size=n + burn)
    x = np.zeros(n + burn)
    for i in range(1, n + burn):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def test_hamed_rao_is_better_calibrated_than_plain_test_under_autocorrelation():
    rng = np.random.default_rng(5)
    series = [_ar1(rng, 0.8) for _ in range(300)]
    plain = np.mean([anomaly.mann_kendall(y)["p"] < 0.05 for y in series])
    corrected = np.mean([anomaly.mann_kendall_hr(y)["p"] < 0.05 for y in series])
    assert plain > 0.3  # the plain test is badly anti-conservative on autocorrelated stocks
    assert corrected < plain  # the correction helps (nominal 5% is still not reached; see docs)


def test_hamed_rao_keeps_nominal_rate_for_independent_data_and_power_for_real_trends():
    rng = np.random.default_rng(6)
    null = np.mean([anomaly.mann_kendall_hr(rng.normal(size=36))["p"] < 0.05 for _ in range(300)])
    assert 0.02 < null < 0.09
    trend = [_ar1(rng, 0.5) + 0.15 * np.arange(36) for _ in range(100)]
    assert np.mean([anomaly.mann_kendall_hr(y)["p"] < 0.05 for y in trend]) > 0.9


def test_benjamini_hochberg_matches_reference_values():
    q = anomaly.benjamini_hochberg(np.array([0.01, 0.04, 0.03, 0.005]))
    assert q == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert anomaly.benjamini_hochberg(np.array([])).size == 0


def test_injected_backlog_courts_are_flagged(dirty, dirty_staged):
    staged, findings = dirty_staged
    clean = staged[~staged["row_id"].isin(validate.critical_row_ids(findings))]
    trends = anomaly.pending_trends(clean, dirty.courts)
    flagged = set(trends.loc[trends["increasing"] == 1, "court_id"])
    injected = set(dirty.ledger.loc[dirty.ledger["defect_type"] == "backlog_court", "court_id"])
    assert injected <= flagged


def test_false_flag_rate_on_clean_data_is_small(clean_ds):
    staged, _ = ingest.standardize(clean_ds.activity.astype(str))
    trends = anomaly.pending_trends(staged, clean_ds.courts)
    assert trends["increasing"].mean() < 0.08
    assert len(anomaly.volume_findings(staged)) < 0.001 * len(staged)
