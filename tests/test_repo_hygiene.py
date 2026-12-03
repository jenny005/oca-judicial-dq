"""Keep documentation and CI configuration honest: a stale rule table or a broken workflow
should fail the build, not surprise a reviewer."""

from pathlib import Path

import pytest
import yaml

from ojdq.annual import ANNUAL_RULES
from ojdq.validate import RULES

ROOT = Path(__file__).resolve().parents[1]


def test_rules_doc_lists_every_rule():
    text = (ROOT / "docs/RULES.md").read_text()
    missing = [rid for rid in RULES if rid not in text]
    assert not missing, f"docs/RULES.md is missing {missing}"


@pytest.mark.parametrize("name", ["ci.yml", "cd.yml", "data-pipeline.yml"])
def test_workflows_are_valid_yaml_with_triggers_and_jobs(name):
    data = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    assert "jobs" in data and (data.get("on") or data.get(True))
    for job in data["jobs"].values():
        assert "runs-on" in job and job["steps"]


def test_ci_gates_the_gate():
    """CI must prove the strict gate blocks bad data and admits clean data."""
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "--gate strict" in ci and "-eq 2" in ci and "--no-defects" in ci


def test_compose_file_parses():
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert {"synth", "pipeline", "site"} <= set(data["services"])


def test_rules_doc_lists_every_annual_rule():
    text = (ROOT / "docs/RULES.md").read_text()
    missing = [rid for rid in ANNUAL_RULES if rid not in text]
    assert not missing, f"docs/RULES.md is missing {missing}"
