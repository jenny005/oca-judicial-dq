"""Optional LLM narration. NOT exercised by CI (needs an API key); the grounding check is.

A narrator is any callable (question, facts, draft) -> str. The assistant verifies the returned
text with `grounding.verify` and falls back to the deterministic draft if any number in it is
not present in the retrieved facts. The model never sees raw case-level data - only the
aggregate facts returned by governed SQL queries.
"""

from __future__ import annotations

import json
import os

SYSTEM = (
    "You write short, plain-English summaries of court-administration statistics. "
    "Use ONLY the numbers in the provided JSON facts; never compute new numbers, estimate, "
    "or speculate about causes. Do not comment on any judicial decision or individual case."
)


def anthropic_narrator(model: str | None = None):
    import anthropic  # optional dependency: pip install '.[llm]'

    client = anthropic.Anthropic()
    model = model or os.environ.get("OJDQ_LLM_MODEL", "claude-sonnet-5-5")

    def narrate(question: str, facts: dict, draft: str) -> str:
        msg = client.messages.create(
            model=model,
            max_tokens=600,
            system=SYSTEM,
            messages=[
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nFacts (JSON):\n{json.dumps(facts, default=str)}\n\n"
                    f"Deterministic draft to improve:\n{draft}",
                }
            ],
        )
        return msg.content[0].text

    return narrate
