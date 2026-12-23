"""One response schema per caller, whatever the provider.

Callers write the plain form Gemini accepts (``type`` in either case, ``nullable``, optional keys).
OpenAI's strict mode wants more: every object closed, every property required, and "optional" said
as "may be null".
"""

from typing import Any

_COMPOUND = ("object", "array")


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    kind = schema.get("type")
    if kind in _COMPOUND:
        return {"anyOf": [schema, {"type": "null"}]}
    if isinstance(kind, str):
        schema = {**schema, "type": [kind, "null"]}
        if "enum" in schema:
            schema["enum"] = [*schema["enum"], None]
    return schema


def to_strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The same contract as OpenAI's strict structured output wants it. The input is not changed."""
    out = {key: value for key, value in schema.items() if key != "nullable"}
    if isinstance(out.get("type"), str):
        out["type"] = out["type"].lower()
    if out.get("type") == "object":
        required = set(schema.get("required") or ())
        properties = {}
        for name, child in (schema.get("properties") or {}).items():
            strict = to_strict_json_schema(child)
            already_nullable = bool(child.get("nullable"))
            properties[name] = strict if name in required or already_nullable else _nullable(strict)
        out.update(properties=properties, required=list(properties), additionalProperties=False)
    elif out.get("type") == "array" and isinstance(schema.get("items"), dict):
        out["items"] = to_strict_json_schema(schema["items"])
    return _nullable(out) if schema.get("nullable") else out
