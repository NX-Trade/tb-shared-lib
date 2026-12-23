"""Read a stored AI exchange back as instructions, question and answer, for any provider (pure)."""

import json
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class Transcript:
    """The human-readable parts of one stored request and response; None where a part is absent."""

    system: Optional[str] = None
    user: Optional[str] = None
    answer: Optional[str] = None


def _loads(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text) if text else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _join(parts: Any) -> Optional[str]:
    """The text of a list of content parts (a refusal is text), without the model's thoughts."""
    if isinstance(parts, str):
        return parts
    texts = [
        p.get("text") or p.get("refusal") or ""
        for p in parts or []
        if isinstance(p, dict) and not p.get("thought")
    ]
    return "".join(texts) or None


def read_transcript(request_text: str, response_text: str) -> Transcript:
    """Split the stored bodies. An unknown shape gives an empty transcript, never an error."""
    request, response = _loads(request_text), _loads(response_text)
    if "contents" in request:  # Gemini
        candidates = response.get("candidates") or [{}]
        return Transcript(
            system=_join((request.get("systemInstruction") or {}).get("parts")),
            user=_join([p for c in request["contents"] for p in c.get("parts") or []]),
            answer=_join((candidates[0].get("content") or {}).get("parts")),
        )
    if isinstance(request.get("input"), list):  # OpenAI Responses API
        said = {m.get("role"): _join(m.get("content")) for m in request["input"]}
        parts = [
            p
            for item in response.get("output") or []
            if item.get("type") == "message"
            for p in item.get("content") or []
        ]
        return Transcript(system=said.get("system"), user=said.get("user"), answer=_join(parts))
    return Transcript()
