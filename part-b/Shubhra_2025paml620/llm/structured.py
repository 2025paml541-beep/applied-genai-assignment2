"""Run one registry prompt on one model and return a validated output: render -> chat -> parse -> validate -> repair.

First-pass and after-repair results are kept apart (constraint 9): `first_pass_valid` says whether the model's first
reply parsed and validated; `valid` says whether the final output (after at most `max_repairs` re-prompts) did.

Repair strategy: re-prompting. The model's own reply and the exact validation errors are sent back with the request
to return the corrected JSON object only. Nothing is fixed silently in code: a reply that needs repair is counted as a
first-pass failure.

Failure categories (for error analysis):
    no_json          no JSON object found in the reply (prose, refusal, truncated output)
    invalid_json     a {...} block was found but it is not valid JSON
    schema           JSON parsed but a field is missing, has the wrong type, an unknown value or breaks a range
    business_rule    all fields are well-formed but a business-rule validator (model_validator) rejected the output
    llm_error        the endpoint failed after retries
"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from .client import LLMError, chat

FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


class ParseError(ValueError):
    def __init__(self, kind, msg):
        super().__init__(msg)
        self.kind = kind


def extract_json(text: str) -> tuple[dict, bool]:
    """First balanced {...} object in the reply -> (data, extra_text). extra_text = there was text around it."""
    s = FENCE_RE.sub("", text.strip()).strip()
    start = s.find("{")
    if start < 0:
        raise ParseError("no_json", "no JSON object in the reply")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                block = s[start:i + 1]
                try:
                    data = json.loads(block)
                except json.JSONDecodeError as e:
                    raise ParseError("invalid_json", f"invalid JSON: {e}") from e
                if not isinstance(data, dict):
                    raise ParseError("invalid_json", "the JSON is not an object")
                extra = bool(s[:start].strip() or s[i + 1:].strip())
                return data, extra
    raise ParseError("invalid_json", "unterminated JSON object (reply cut off?)")


def classify_validation_error(e: ValidationError) -> str:
    """A model_validator failure has loc () and type value_error; anything else is a field-level schema error."""
    errs = e.errors()
    if errs and all(err["type"] == "value_error" and not err["loc"] for err in errs):
        return "business_rule"
    return "schema"


def _check(prompt, text, context):
    """-> (validated_output_dict | None, error_kind | None, error_message, extra_text)."""
    try:
        data, extra = extract_json(text)
    except ParseError as e:
        return None, e.kind, str(e), False
    try:
        out = prompt.validate_output(data, context)
        return out.model_dump(mode="json"), None, "", extra
    except ValidationError as e:
        msgs = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'output'}: {err['msg']}" for err in e.errors()[:6])
        return None, classify_validation_error(e), msgs, extra


def run_structured(prompt, input_data, model_key: str, context: dict | None = None, max_repairs: int = 1,
                   use_cache: bool = True) -> dict:
    messages = prompt.render(input_data)
    params = prompt.params
    rec = dict(output=None, first_pass_valid=False, valid=False, error_type=None, error=None, first_error_type=None,
               repairs=0, extra_text=False, reasoning_chars=0, input_tokens=0, output_tokens=0, latency_s=0.0,
               attempts=0, cached=False, raw=[])
    try:
        r = chat(model_key, messages, params, use_cache=use_cache)
    except LLMError as e:
        rec.update(error_type="llm_error", first_error_type="llm_error", error=str(e))
        return rec
    _add(rec, r)
    out, kind, msg, extra = _check(prompt, r.text, context)
    rec.update(first_pass_valid=out is not None, first_error_type=kind, extra_text=extra)

    while out is None and rec["repairs"] < max_repairs:
        rec["repairs"] += 1
        fix = messages + [
            {"role": "assistant", "content": r.text[:6000] or "(empty reply)"},
            {"role": "user", "content": f"Your reply was rejected: {msg}. Return ONLY the corrected JSON object that "
                                        f"matches the schema and the rules above, with no other text."}]
        try:
            r = chat(model_key, fix, params, use_cache=use_cache)
        except LLMError as e:
            kind, msg = "llm_error", str(e)
            break
        _add(rec, r)
        out, kind, msg, extra = _check(prompt, r.text, context)

    rec.update(output=out, valid=out is not None, error_type=kind, error=msg or None)
    return rec


def _add(rec, r):
    rec["input_tokens"] += r.input_tokens
    rec["output_tokens"] += r.output_tokens
    rec["latency_s"] = round(rec["latency_s"] + r.latency_s, 3)
    rec["attempts"] += r.attempts
    rec["cached"] = rec["cached"] or r.cached
    rec["reasoning_chars"] += len(r.reasoning)
    rec["raw"].append(r.text[:4000])
