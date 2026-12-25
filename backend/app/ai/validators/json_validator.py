"""Strict JSON extraction and Pydantic schema validation for AI responses."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.exceptions import AIValidationError

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


def extract_json_payload(raw_text: str) -> dict:
    """Parse a JSON object from raw LLM text, stripping optional think tags and fences."""
    if not raw_text or not raw_text.strip():
        raise AIValidationError("AI returned an empty response instead of JSON.")

    cleaned = _THINK_BLOCK_RE.sub("", raw_text).strip()
    fence_match = _CODE_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as first_exc:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            candidate = cleaned[start : end + 1]
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError as second_exc:
                raise AIValidationError(
                    f"AI output is not valid JSON: {second_exc}"
                ) from second_exc
        else:
            raise AIValidationError(f"AI output is not valid JSON: {first_exc}") from first_exc

    if not isinstance(parsed, dict):
        raise AIValidationError(
            f"Expected top-level JSON object, received {type(parsed).__name__}."
        )
    return parsed


def validate_structured_output(raw_text: str, schema_cls: type[SchemaT]) -> SchemaT:
    """Parse raw text as JSON and validate strictly against a Pydantic schema."""
    payload = extract_json_payload(raw_text)
    try:
        return schema_cls.model_validate(payload)
    except ValidationError as exc:
        raise AIValidationError(
            f"AI JSON failed {schema_cls.__name__} validation: {exc}"
        ) from exc
