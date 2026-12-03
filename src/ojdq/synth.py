"""Synthetic court-activity generator with a ground-truth defect ledger.

IMPORTANT: this data is SYNTHETIC. It exists so CI can test the data-quality rules against
defects whose location is known. It is not OCA data and says nothing about any real court.

Every injected defect is recorded in a ledger so tests can measure recall and precision of
each validation rule, the same way application code is tested against known bugs.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .config import COURT_CASE_TYPES, KEY_COLUMNS, month_index, month_range

BASE_FILINGS = {
    ("district", "civil"): 25,
    ("district", "criminal"): 40,
    ("district", "family"): 30,
    ("district", "juvenile"): 8,
    ("statutory_county", "civil"): 40,
    ("statutory_county", "criminal"): 70,
    ("statutory_county", "family"): 25,
    ("constitutional_county", "civil"): 12,
    ("constitutional_county", "criminal"): 25,
}

# Which validation rule is expected to catch each injected defect.
EXPECTED_RULE = {
    "balance_error": "DQ004",
    "negative_value": "DQ003",
    "duplicate": "DQ006",
    "unknown_county": "DQ007",
    "missing_report": "DQ008",
    "continuity_break": "DQ005",
    "volume_spike": "DQ101",
    "zero_report": "DQ102",
}

# Defect counts at full statewide scale (254 counties); scaled down for small test datasets.
FULL_SCALE_COUNTS = {
    "balance_error": 40,
    "continuity_break": 30,
    "duplicate": 15,
    "negative_value": 10,
    "unknown_county": 5,
    "missing_report": 25,
    "volume_spike": 12,
    "zero_report": 12,
    "backlog_court": 8,
}


@dataclass
class Dataset:
    activity: pd.DataFrame
    counties: pd.DataFrame
    courts: pd.DataFrame
    ledger: pd.DataFrame


def make_reference(n_counties: int, n_regions: int, rng: np.random.Generator):
    ids = [f"{i:03d}" for i in range(1, n_counties + 1)]
    counties = pd.DataFrame(
        {
            "county_id": ids,
            "county_name": [f"Synthetic County {i}" for i in ids],
            "region": 1 + (np.arange(n_counties) * n_regions) // n_counties,
        }
    )
    size = rng.lognormal(0, 0.8, n_counties)
    rows = []
    for cid, sz in zip(ids, size, strict=True):
        rows.append((f"{cid}-CC1", cid, "constitutional_county"))
        if rng.random() < 0.2 or sz > 2:
            rows.append((f"{cid}-SC1", cid, "statutory_county"))
        if rng.random() < 0.6 or sz > 1.5:
            for n in range(1 + int(sz > 2) + int(sz > 3.5)):
                rows.append((f"{cid}-D{n + 1}", cid, "district"))
    courts = pd.DataFrame(rows, columns=["court_id", "county_id", "court_type"])
    court_size = {c: size[int(cid) - 1] * rng.lognormal(0, 0.3) for c, cid, _ in rows}
    return counties, courts, court_size


def _generate(courts, court_size, periods, rng, backlog_courts) -> pd.DataFrame:
    series = []
    for court_id, county_id, ctype in courts.itertuples(index=False):
        for case_type in COURT_CASE_TYPES[ctype]:
            lam = BASE_FILINGS[(ctype, case_type)] * court_size[court_id]
            if court_id in backlog_courts:
                clear = 0.78
            else:
                clear = float(np.clip(rng.normal(1.0, 0.02), 0.94, 1.06))
            series.append(
                (court_id, county_id, ctype, case_type, lam, clear, court_id in backlog_courts)
            )
    cols = ["court_id", "county_id", "court_type", "case_type", "lam", "clear", "backlog"]
    s = pd.DataFrame(series, columns=cols)
    s = s.sort_values(["court_id", "case_type"]).reset_index(drop=True)
    n, t = len(s), len(periods)
    months = np.array([int(p[5:7]) for p in periods])
    season = 1 + 0.12 * np.sin(2 * np.pi * (months - 1) / 12)
    lam, clear = s["lam"].to_numpy(), s["clear"].to_numpy()

    # Healthy courts start at their equilibrium backlog; structurally failing courts start at 4 months.
    start_clear = np.where(s["backlog"].to_numpy(), 1.0, np.minimum(clear, 1.0))
    pend = np.round(lam * (4 + 20 * (1 - start_clear))).astype(int)
    keys = ("begin", "added", "disposed", "adj", "end")
    out = {key: np.zeros((n, t), dtype=int) for key in keys}
    for j in range(t):
        added = rng.poisson(lam * season[j])
        # Courts work harder when backlog builds up: a mild feedback keeps healthy courts
        # stationary, while a structural shortfall (clear << 1) still produces a steady climb.
        target = lam * season[j] * clear + 0.05 * (pend - 4 * lam)
        disposed = np.minimum(rng.poisson(np.maximum(target, 0)), pend + added)
        adj = rng.choice([-2, -1, 0, 1, 2], p=[0.01, 0.02, 0.94, 0.02, 0.01], size=n)
        adj = np.maximum(adj, -(pend + added - disposed))
        end = pend + added - disposed + adj
        for key, arr in zip(keys, (pend, added, disposed, adj, end), strict=True):
            out[key][:, j] = arr
        pend = end

    df = pd.DataFrame(
        {
            "county_id": np.repeat(s["county_id"].to_numpy(), t),
            "court_id": np.repeat(s["court_id"].to_numpy(), t),
            "court_type": np.repeat(s["court_type"].to_numpy(), t),
            "case_type": np.repeat(s["case_type"].to_numpy(), t),
            "period": np.tile(periods, n),
            "pending_begin": out["begin"].ravel(),
            "added": out["added"].ravel(),
            "disposed": out["disposed"].ravel(),
            "adjustments": out["adj"].ravel(),
            "pending_end": out["end"].ravel(),
        }
    )
    df["_lam"] = np.repeat(lam, t)
    df["_t"] = np.tile(np.arange(t), n)
    return df


def _scaled(n_counties: int) -> dict[str, int]:
    scale = n_counties / 254
    return {k: max(3, round(v * scale)) for k, v in FULL_SCALE_COUNTS.items()}


def _end_period(start: str, months: int) -> str:
    idx = month_index(start) + months - 1
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def make_dataset(
    n_counties: int = 254,
    n_regions: int = 11,
    start: str = "2022-09",
    months: int = 36,
    seed: int = 42,
    defects: bool = True,
) -> Dataset:
    rng = np.random.default_rng(seed)
    periods = month_range(start, _end_period(start, months))
    counties, courts, court_size = make_reference(n_counties, n_regions, rng)
    k = _scaled(n_counties)

    backlog: set[str] = set()
    if defects:
        ranked = sorted(court_size, key=court_size.get, reverse=True)
        pool = ranked[: max(k["backlog_court"] * 4, 12)]
        backlog = {str(c) for c in rng.choice(pool, size=k["backlog_court"], replace=False)}

    df = _generate(courts, court_size, periods, rng, backlog)
    ledger: list[dict] = []
    if defects:
        df, ledger = _inject(df, k, rng, backlog)
    activity = df.drop(columns=["_lam", "_t"]).reset_index(drop=True)
    ledger_df = pd.DataFrame(ledger, columns=["defect_type", *KEY_COLUMNS])
    return Dataset(activity, counties, courts, ledger_df)


def _inject(df: pd.DataFrame, k: dict[str, int], rng, backlog: set[str]):
    n_t = int(df["_t"].max()) + 1
    t = df["_t"].to_numpy()
    lam = df["_lam"].to_numpy()
    n = len(df)
    series_end = (np.arange(n) // n_t + 1) * n_t  # exclusive end position of each row's series
    used = np.zeros(n, dtype=bool)
    ledger: list[dict] = [
        {"defect_type": "backlog_court", "court_id": c, "case_type": None, "period": None}
        for c in sorted(backlog)
    ]

    def pick(count: int, mask: np.ndarray) -> np.ndarray:
        cand = np.flatnonzero(mask & ~used)
        chosen = rng.choice(cand, size=min(count, len(cand)), replace=False)
        used[chosen] = True
        return chosen

    def log(kind: str, idx) -> None:
        for i in idx:
            ledger.append(
                {
                    "defect_type": kind,
                    "court_id": df.at[i, "court_id"],
                    "case_type": df.at[i, "case_type"],
                    "period": df.at[i, "period"],
                }
            )

    # 1. Continuity break: level-shift this and all later months of the series (begin AND end,
    #    so each row still balances) while the previous month's pending_end is left alone.
    idx = pick(k["continuity_break"], (t >= 1) & (t <= n_t - 2))
    for i in idx:
        shift = int(rng.integers(5, 40))
        df.loc[i : series_end[i] - 1, ["pending_begin", "pending_end"]] += shift
    log("continuity_break", idx)

    # 2. Balance error: pending_end does not equal begin + added - disposed + adjustments.
    idx = pick(k["balance_error"], np.ones(n, bool))
    for i in idx:
        df.at[i, "pending_end"] += int(rng.integers(5, 60))
    log("balance_error", idx)

    # 3. Negative value: sign flip on `added` (also breaks the balance equation).
    idx = pick(k["negative_value"], df["added"].to_numpy() > 5)
    for i in idx:
        df.at[i, "added"] = -df.at[i, "added"]
    log("negative_value", idx)

    # 4. Volume spike: added and disposed inflated 6x (e.g. cumulative vs monthly), with
    #    `adjustments` absorbing the difference so balance and continuity stay intact.
    idx = pick(k["volume_spike"], (lam >= 30) & (df["added"].to_numpy() >= 20))
    for i in idx:
        begin, a, d, end = (
            int(df.at[i, c]) for c in ("pending_begin", "added", "disposed", "pending_end")
        )
        new_a = 6 * a
        new_d = min(6 * d, begin + new_a)
        df.at[i, "added"], df.at[i, "disposed"] = new_a, new_d
        df.at[i, "adjustments"] = end - (begin + new_a - new_d)
    log("volume_spike", idx)

    # 5. Zero report: a busy court files an all-zero month (adjustments absorb the difference).
    idx = pick(k["zero_report"], lam >= 30)
    for i in idx:
        df.at[i, "adjustments"] = int(df.at[i, "pending_end"]) - int(df.at[i, "pending_begin"])
        df.at[i, "added"] = 0
        df.at[i, "disposed"] = 0
    log("zero_report", idx)

    # 6. Unknown county code.
    idx = pick(k["unknown_county"], np.ones(n, bool))
    df.loc[idx, "county_id"] = "999"
    log("unknown_county", idx)

    # 7. Duplicate rows appended at the end of the file.
    idx = pick(k["duplicate"], np.ones(n, bool))
    dups = df.loc[idx].copy()
    log("duplicate", idx)

    # 8. Missing reports: drop every case-type row of a court-month not touched above.
    touched = set(zip(df.loc[used, "court_id"], df.loc[used, "period"], strict=True))
    court_months = df[["court_id", "period"]].drop_duplicates()
    court_months = court_months[
        [
            (c, p) not in touched
            for c, p in zip(court_months["court_id"], court_months["period"], strict=True)
        ]
    ]
    pick_cm = court_months.sample(
        n=min(k["missing_report"], len(court_months)), random_state=int(rng.integers(1 << 31))
    )
    drop = (
        df.merge(pick_cm.assign(_drop=True), on=["court_id", "period"], how="left")["_drop"]
        .fillna(False)
        .to_numpy(bool)
    )
    log("missing_report", np.flatnonzero(drop))
    df = pd.concat([df.loc[~drop], dups], ignore_index=True)
    return df, ledger


def write_dataset(
    ds: Dataset,
    activity_path: str | Path,
    ref_dir: str | Path,
    ledger_path: str | Path | None = None,
):
    activity_path, ref_dir = Path(activity_path), Path(ref_dir)
    activity_path.parent.mkdir(parents=True, exist_ok=True)
    ref_dir.mkdir(parents=True, exist_ok=True)
    ds.activity.to_csv(activity_path, index=False)
    ds.counties.to_csv(ref_dir / "counties.csv", index=False)
    ds.courts.to_csv(ref_dir / "courts.csv", index=False)
    if ledger_path is not None:
        ds.ledger.to_csv(ledger_path, index=False)
