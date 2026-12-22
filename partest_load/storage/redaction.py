"""Redaction at the persistence boundary for optional raw load results."""

from __future__ import annotations

from typing import Any, Mapping

from partest.redact import (
    DEFAULT_SENSITIVE_BODY_KEYS,
    redact_headers,
    redact_mapping,
    redact_text,
    redact_url,
)


def redact_raw_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Return a persistence-safe copy of one worker result.

    Mapping keys and nested payloads go through the family redactor. Free-text errors and
    concrete URLs need their own passes: response text has no mapping structure and URLs
    may carry credentials, query tokens or session identifiers.
    """
    safe = redact_mapping(
        dict(result),
        sensitive_keys=set(DEFAULT_SENSITIVE_BODY_KEYS) | {"api_token"},
        depth=12,
    )
    if "url" in safe:
        safe["url"] = redact_url(safe["url"])
    if "error" in safe and safe["error"] is not None:
        safe["error"] = redact_text(str(safe["error"]))
    if "headers" in safe:
        safe["headers"] = redact_headers(safe["headers"])
    return safe


__all__ = ["redact_raw_result"]
