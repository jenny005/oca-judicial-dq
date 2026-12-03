import pytest

from ojdq import grounding, synth
from ojdq.assistant import SUPPORTED, Assistant
from ojdq.pipeline import run_pipeline


@pytest.fixture(scope="module")
def assistant(tmp_path_factory, dirty):
    d = tmp_path_factory.mktemp("assistant")
    synth.write_dataset(dirty, d / "a.csv", d / "ref")
    run_pipeline(
        input_path=d / "a.csv",
        ref_dir=d / "ref",
        db_path=d / "o/db",
        site_dir=d / "s",
        out_dir=d / "o",
        source_label="synthetic demo",
    )
    return Assistant(d / "o/db")


@pytest.mark.parametrize(
    "question,intent",
    list(
        zip(
            SUPPORTED,
            ["incomplete_reports", "pending_trend", "math_inconsistency", "quarterly_summary"],
            strict=True,
        )
    ),
)
def test_supported_questions_route_correctly(assistant, question, intent):
    ans = assistant.ask(question)
    assert ans.intent == intent
    assert ans.citations and ans.citations[0]["run_id"] == assistant.run["run_id"]
    assert "Citations:" in ans.render()


@pytest.mark.parametrize("question", SUPPORTED)
def test_deterministic_text_is_number_grounded(assistant, question):
    ans = assistant.ask(question)
    report = grounding.verify(ans.text, ans.facts)
    assert report.ok, report.ungrounded


def test_math_answer_cites_source_rows(assistant):
    ans = assistant.ask("Which records contain mathematical inconsistencies?")
    assert ans.citations[0]["source_rows"]


def test_quarter_can_be_selected(assistant):
    assert "FY2024 Q2" in assistant.ask("quarterly summary for FY2024 Q2").text


def test_unsupported_question_is_refused_not_guessed(assistant):
    ans = assistant.ask("Who will win the next judicial election?")
    assert ans.intent == "unsupported" and ans.table.empty and not ans.citations


def test_hallucinating_narrator_is_rejected(assistant):
    def liar(question, facts, draft):
        return "Clearance improved to 123.4% and 9,999 cases were filed."

    db = assistant.conn.execute("PRAGMA database_list").fetchone()[2]
    ans = Assistant(db, liar).ask("Generate a quarterly summary of judicial workload.")
    assert ans.narration_rejected and "9,999" not in ans.text


def test_faithful_narrator_is_accepted(assistant):
    db = assistant.conn.execute("PRAGMA database_list").fetchone()[2]
    narrated = Assistant(db, lambda q, facts, draft: "In short: " + draft)
    ans = narrated.ask("Which counties have incomplete monthly reports?")
    assert ans.text.startswith("In short:") and not ans.narration_rejected


# --- grounding unit tests -------------------------------------------------------------------
def test_grounding_handles_percent_commas_and_identifiers():
    facts = {"clearance_pct": 99.7, "filings": 271150, "period": "2025-03", "label": "FY2025"}
    assert grounding.verify("Clearance was 99.7% on 271,150 filings in 2025-03 (FY2025).", facts).ok
    assert not grounding.verify("Clearance was 97.1%.", facts).ok
    assert grounding.verify("A fraction 0.997 is the same as 99.7%.", {"x": 0.997}).ok
