"""The rules every response follows (API-Test-Design.md §6 and X-12), checked on every response
the suite receives, from the Tavern tests and from the fixtures alike, so no test repeats them:

- a body is ``application/json``; a ``204`` has none;
- every ``4xx``/``5xx`` body is the error envelope (``schemas/error.json``);
- no body contains ``password``, ``password_hash`` or ``auth_subject``;
- ``*_at`` timestamps are ISO 8601 UTC (GEN-05) and ``duration`` is ``[h:]m:ss`` (GEN-07);
- an ``ETag`` is a strong, quoted integer version.

A violation fails the test that sent the request.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from . import schemas

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
DURATION = re.compile(r"^(\d+:)?\d{1,2}:\d{2}$")
ETAG = re.compile(r'^"\d+"$')
SECRET_FIELDS = frozenset({"password", "password_hash", "auth_subject"})
#: 406 means the client refused JSON, so the server can't send the envelope.
NO_ENVELOPE = frozenset({406})


class ContractViolation(AssertionError):
    """A response broke one of the rules every response follows."""


def violations(status: int, headers: Mapping[str, str], body: str) -> list[str]:
    found: list[str] = []
    etag = headers.get("ETag")
    if etag is not None and not ETAG.match(etag):
        found.append(f'ETag must match "<integer>" but was {etag}')
    has_body = bool(body)
    if status == 204:
        if has_body:
            found.append("204 must have no body")
        return found
    if status in NO_ENVELOPE:
        return found
    if not has_body:
        if status >= 400:
            found.append("an error must have the error envelope as its body, but it had no body")
        return found
    if headers.get("Content-Encoding"):
        return found  # left compressed on purpose (X-10)
    content_type = headers.get("Content-Type", "")
    if not content_type.startswith("application/json"):
        found.append(f"Content-Type must be application/json but was {content_type or '(none)'}")
        return found
    try:
        tree = json.loads(body)
    except ValueError as e:
        found.append(f"body is not valid JSON: {e}")
        return found
    if status >= 400:
        found += [f"error envelope: {e}" for e in schemas.errors("error", tree)]
    _walk(tree, "$", found)
    return found


def _walk(node: Any, path: str, found: list[str]) -> None:
    if isinstance(node, dict):
        for name, value in node.items():
            child = f"{path}.{name}"
            if name in SECRET_FIELDS:
                found.append(f"secret field must never be sent: {child}")
            if name.endswith("_at") and isinstance(value, str) and not TIMESTAMP.match(value):
                found.append(f"timestamp must be ISO 8601 UTC (GEN-05): {child} = {value!r}")
            if name == "duration" and isinstance(value, str) and not DURATION.match(value):
                found.append(f"duration must be [h:]m:ss (GEN-07): {child} = {value!r}")
            _walk(value, child, found)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _walk(item, f"{path}[{i}]", found)


def check(response: Any) -> None:
    """Check a ``requests.Response``; raise :class:`ContractViolation` listing every broken rule."""
    found = violations(response.status_code, response.headers, response.text)
    if found:
        request = response.request
        body = response.text if len(response.text) <= 1500 else response.text[:1500] + "…"
        listed = "\n  - ".join(found)
        raise ContractViolation(
            f"Contract invariant broken by {request.method} {request.url} → {response.status_code}:\n"
            f"  - {listed}\nBody: {body}"
        )
