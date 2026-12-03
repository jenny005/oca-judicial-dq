"""Number-grounding guardrail for generated narrative.

The assistant may only state numbers that exist in the verified facts it retrieved. Any
narrative (deterministic or LLM-written) is checked: every number in the text must match a
number in the facts, otherwise the narrative is rejected and the deterministic draft is used.
This is a mechanical control against invented statistics; it does not replace human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

NUM_RE = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?%?")


def _to_float(token: str) -> float:
    return float(token.replace(",", "").replace("%", ""))


def extract_numbers(text: str) -> list[tuple[str, float]]:
    return [(m.group(0), _to_float(m.group(0))) for m in NUM_RE.finditer(text)]


def allowed_numbers(facts: Any) -> list[float]:
    out: list[float] = []

    def walk(node: Any) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            out.append(float(node))
        elif isinstance(node, str):
            out.extend(v for _, v in extract_numbers(node))
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple, set)):
            for v in node:
                walk(v)

    walk(facts)
    return out


@dataclass
class GroundingReport:
    ok: bool
    ungrounded: list[str] = field(default_factory=list)


def verify(text: str, facts: Any, tol: float = 0.051) -> GroundingReport:
    allowed = allowed_numbers(facts)
    bad = []
    for token, value in extract_numbers(text):
        pct = token.endswith("%")
        ok = any(abs(value - a) <= tol or (pct and abs(value - a * 100) <= tol) for a in allowed)
        if not ok:
            bad.append(token)
    return GroundingReport(ok=not bad, ungrounded=bad)
