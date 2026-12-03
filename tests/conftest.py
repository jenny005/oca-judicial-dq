import pytest

from ojdq import ingest, synth, validate


@pytest.fixture(scope="session")
def dirty():
    """Small synthetic dataset (40 counties) with injected defects and a ground-truth ledger."""
    return synth.make_dataset(n_counties=40, seed=7)


@pytest.fixture(scope="session")
def clean_ds():
    return synth.make_dataset(n_counties=40, seed=7, defects=False)


@pytest.fixture(scope="session")
def dirty_staged(dirty):
    staged, _ = ingest.standardize(dirty.activity.astype(str))
    findings = validate.validate(staged, dirty.counties, dirty.courts)
    return staged, findings


def keys(df):
    return set(zip(df["court_id"], df["case_type"], df["period"], strict=True))
