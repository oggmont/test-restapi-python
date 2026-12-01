"""Checks Tavern can't express in YAML (API-Test-Design.md §13), for ``verify_response_with``:

.. code-block:: yaml

    verify_response_with:
      - function: runlist_tests.verify:schema
        extra_kwargs: {name: playlist-detail}
      - function: runlist_tests.verify:track_order
        extra_kwargs: {expected: ["{catalog.t1}", "{catalog.t2}"]}

Each function takes the ``requests.Response`` first and raises ``AssertionError`` with a message
that names what was expected and what came back. Paths are JMESPath (``items[].track.track_id``).
Values that Tavern formats arrive as strings; IDs are compared as strings, so ``"42"`` equals ``42``.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

import jmespath

from . import schemas


def _json(response: Any) -> Any:
    try:
        return response.json()
    except ValueError as e:
        raise AssertionError(f"Expected a JSON body, got: {response.text[:300]!r}") from e


def _search(path: str, body: Any) -> Any:
    return body if path in ("", "@") else jmespath.search(path, body)


def _s(values: Iterable[Any]) -> list[str]:
    return [str(v) for v in values]


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return list(value)


def collate(text: str) -> str:
    """Accent- and case-insensitive sort key: ``Ébano`` sorts as ``ebano``."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()


# ------------------------------------------------------------------------------------------ shapes


def schema(response: Any, name: str) -> None:
    """The body matches ``schemas/<name>.json``."""
    schemas.validate(name, _json(response))


def paged(response: Any, limit: int | str = 20, offset: int | str = 0) -> None:
    """A paged list (§6): ``items`` array, ``limit``/``offset`` echo the request, ``total ≥ len(items)``,
    ``len(items) ≤ limit``."""
    body = _json(response)
    items = body.get("items")
    assert isinstance(items, list), f"items must be an array: {body}"
    assert body.get("limit") == int(limit), f"limit must echo {limit}, was {body.get('limit')}"
    assert body.get("offset") == int(offset), f"offset must echo {offset}, was {body.get('offset')}"
    assert body.get("total", 0) >= len(items), f"total {body.get('total')} < {len(items)} items"
    assert len(items) <= int(limit), f"{len(items)} items > limit {limit}"


# ------------------------------------------------------------------------------------------ errors


def invalid_fields(response: Any, fields: list[str] | str, code: str | None = None) -> None:
    """``error.details[].field`` names each of ``fields`` (``track_ids`` also matches
    ``track_ids[0]`` and ``track_ids.x``), and ``error.code`` is ``code`` when given."""
    error = _json(response).get("error", {})
    if code:
        assert error.get("code") == code, f"error.code must be {code!r}, was {error.get('code')!r}: {error}"
    named = [d.get("field", "") for d in error.get("details") or []]
    for wanted in _as_list(fields):
        assert any(f == wanted or re.match(rf"^{re.escape(wanted)}[\[.]", f) for f in named), (
            f"error.details must name field {wanted!r}; it names {named}: {error}"
        )


# ------------------------------------------------------------------------------------------- lists


def contains(response: Any, path: str, value: Any) -> None:
    """The values at ``path`` (``items[].username``) include ``value``."""
    found = _s(_search(path, _json(response)) or [])
    assert str(value) in found, f"{path} must contain {value!r}; it has {found}"


def not_contains(response: Any, path: str, value: Any) -> None:
    found = _s(_search(path, _json(response)) or [])
    assert str(value) not in found, f"{path} must not contain {value!r}; it has {found}"


def contains_all(response: Any, path: str, values: list[Any] | str) -> None:
    found = _s(_search(path, _json(response)) or [])
    missing = [v for v in _s(_as_list(values)) if v not in found]
    assert not missing, f"{path} must contain {missing}; it has {found}"


def equals(response: Any, path: str, expected: list[Any] | str) -> None:
    """The values at ``path``, in order, are exactly ``expected``."""
    found = _s(_search(path, _json(response)) or [])
    wanted = _s(_as_list(expected))
    assert found == wanted, f"{path} must be {wanted}, was {found}"


def every(response: Any, path: str, key: str, value: Any) -> None:
    """Every element at ``path`` has ``key`` equal to ``value`` (an empty list fails: nothing was checked)."""
    items = _search(path, _json(response)) or []
    assert items, f"{path} is empty: nothing to check"
    wrong = [i for i in items if str(i.get(key)).lower() != str(value).lower()]
    assert not wrong, f"every {path} must have {key}={value!r}; these don't: {wrong[:3]}"


def every_has(response: Any, path: str, keys: list[str] | str) -> None:
    """Every element at ``path`` has each of ``keys``."""
    items = _search(path, _json(response)) or []
    assert items, f"{path} is empty: nothing to check"
    for key in _as_list(keys):
        lacking = [i for i in items if key not in i]
        assert not lacking, f"every {path} must have {key!r}; this doesn't: {lacking[0]}"


def count(response: Any, path: str, expected: int | str | None = None, at_most: int | str | None = None) -> None:
    found = _search(path, _json(response))
    n = len(found or [])
    if expected is not None:
        assert n == int(expected), f"{path} must have {expected} elements, has {n}: {found}"
    if at_most is not None:
        assert n <= int(at_most), f"{path} must have at most {at_most} elements, has {n}"


def distinct(response: Any, path: str) -> None:
    found = _s(_search(path, _json(response)) or [])
    assert len(found) == len(set(found)), f"{path} must hold distinct values: {found}"


def empty_page(response: Any) -> None:
    """``items`` is ``[]`` and, where the list has one, ``total`` is 0."""
    body = _json(response)
    assert body.get("items") == [], f"items must be [], was {body.get('items')}"
    if "total" in body:
        assert body["total"] == 0, f"total must be 0, was {body['total']}"


def no_key(response: Any, path: str, key: str) -> None:
    """None of the objects at ``path`` (or the object itself) has ``key``."""
    found = _search(path, _json(response))
    for obj in found if isinstance(found, list) else [found]:
        assert key not in (obj or {}), f"{key!r} must not be present at {path}: {obj}"


def _same(actual: Any, wanted: Any) -> bool:
    if wanted is None or actual is None:
        return actual is wanted or (str(wanted).lower() in ("none", "null") and actual is None)
    if isinstance(actual, bool):
        return str(actual).lower() == str(wanted).lower()
    return str(actual) == str(wanted)


def item_has(response: Any, where: dict[str, Any], has: dict[str, Any], path: str = "items") -> None:
    """The element of ``path`` matching ``where`` exists and has the values in ``has`` (dotted keys
    like ``owner.username`` are JMESPath). ``"null"`` means JSON null."""
    items = _search(path, _json(response)) or []
    match = [i for i in items if all(_same(jmespath.search(k, i), v) for k, v in where.items())]
    assert match, f"no element of {path} matches {where}; elements: {[{k: i.get(k) for k in where} for i in items]}"
    for key, wanted in has.items():
        actual = jmespath.search(key, match[0])
        assert _same(actual, wanted), f"{path}[{where}].{key} must be {wanted!r}, was {actual!r}"


def value(response: Any, path: str, expected: Any) -> None:
    """The single value at ``path`` equals ``expected`` (compared as text; ``"null"`` is null)."""
    actual = _search(path, _json(response))
    assert _same(actual, expected), f"{path} must be {expected!r}, was {actual!r}"


def differs(response: Any, path: str, other: Any) -> None:
    """The value at ``path`` is not ``other`` (a rotated token, a new ID)."""
    actual = _search(path, _json(response))
    assert actual is not None and str(actual) != str(other), f"{path} must differ from {other!r}, was {actual!r}"


def delta(response: Any, path: str, before: Any, by: int | str) -> None:
    """The number at ``path`` is ``before + by`` (a counter that moved)."""
    actual = _search(path, _json(response))
    assert actual == int(before) + int(by), (
        f"{path} must be {before} {int(by):+d} = {int(before) + int(by)}, was {actual}"
    )


def at_most(response: Any, path: str, other: Any) -> None:
    actual = _search(path, _json(response))
    assert actual <= int(other), f"{path} must be ≤ {other}, was {actual}"


def header_endswith(response: Any, name: str, suffix: str) -> None:
    """A header (``Location``) ends with ``suffix`` (it may be absolute or relative)."""
    actual = response.headers.get(name)
    assert actual and actual.endswith(suffix), f"{name} must end with {suffix!r}, was {actual!r}"


def location(response: Any, template: str) -> None:
    """``Location`` ends with ``template`` after replacing ``<field>`` with the body's value:
    ``/api/v1/playlists/<playlist_id>``."""
    body = _json(response)
    expected = re.sub(r"<([a-z_.]+)>", lambda m: str(jmespath.search(m.group(1), body)), template)
    header_endswith(response, "Location", expected)


def no_header(response: Any, name: str) -> None:
    assert name not in response.headers, f"{name} must not be sent, was {response.headers.get(name)!r}"


def header_contains(response: Any, name: str, part: str) -> None:
    actual = response.headers.get(name) or ""
    assert part in actual, f"{name} must contain {part!r}, was {actual!r}"


def non_empty(response: Any, path: str = "@") -> None:
    found = _search(path, _json(response))
    assert isinstance(found, list) and found, f"{path} must be a non-empty array, was {found!r}"


def paged_contains(response: Any, path: str, value: Any, page_size: int = 100) -> None:
    """Some page of the list this response started holds ``value`` at ``path`` (``items[].album_id``).
    Follows ``offset`` with the same request (URL, headers) until ``total`` is reached."""
    import requests  # local: only this check sends requests of its own

    body = _json(response)
    request = response.request
    headers = {k: v for k, v in request.headers.items() if k in ("Authorization", "Accept")}
    offset = 0
    while True:
        if str(value) in _s(_search(path, body) or []):
            return
        offset += len(body.get("items", []))
        if not body.get("items") or offset >= body.get("total", 0):
            break
        url = requests.Request("GET", request.url, params={"limit": page_size, "offset": offset}).prepare().url
        body = requests.get(url, headers=headers, timeout=20).json()
    raise AssertionError(f"no page of {request.url} has {value!r} at {path} (read {offset} items)")


def unknown_filter(response: Any) -> None:
    """Q-T-05: an unknown filter value answers either ``422`` or ``200`` with no items. The answer
    is attached to the report, so it can be written into the design once the contract decides."""
    status = response.status_code
    if status == 200:
        assert _json(response).get("items") == [], f"a 200 must have no items: {response.text[:300]}"
    else:
        assert status == 422, f"must be 422 or 200 with []; was {status}"
    try:
        import allure

        allure.dynamic.parameter("Q-T-05 answer", f"{status}")
    except Exception:  # noqa: BLE001 - reporting is optional
        pass


def tree_ids_distinct(response: Any, key: str = "genre_id", children: str = "children") -> None:
    """No node of a tree (``/genres``) appears twice."""
    seen: list[Any] = []

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            seen.append(node[key])
            walk(node.get(children) or [])

    walk(_json(response))
    dupes = sorted({i for i in seen if seen.count(i) > 1})
    assert not dupes, f"{key}s appear more than once: {dupes}"


def sorted_by_keys(response: Any, keys: list[str] | str, path: str = "items") -> None:
    """The elements at ``path`` are ordered by ``keys`` (``disc_number``, then ``track_number``)."""
    items = _search(path, _json(response)) or []
    names = _as_list(keys)
    tuples = [tuple(i.get(k) for k in names) for i in items]
    assert tuples == sorted(tuples), f"{path} must be ordered by {names}: {tuples}"


# ------------------------------------------------------------------------------------------- order


def sorted_by(
    response: Any, path: str = "items[].name", descending: bool | str = False, text: bool | str = True
) -> None:
    """The values at ``path`` are sorted (text: accent- and case-insensitive)."""
    found = _search(path, _json(response)) or []
    desc = str(descending).lower() == "true"
    as_text = str(text).lower() == "true"
    keyed = [collate(v) if as_text else v for v in found]
    nulls_last = [v for v in keyed if v is not None] + [v for v in keyed if v is None]
    assert keyed == nulls_last, f"{path}: nulls must come last: {found}"
    present = [v for v in keyed if v is not None]
    assert present == sorted(present, reverse=desc), f"{path} must be sorted{' descending' if desc else ''}: {found}"


def track_order(response: Any, expected: list[Any] | str, path: str = "items[].track.track_id") -> None:
    """A playlist's entries hold exactly ``expected`` in that order, at positions 1..n (PLT-12)."""
    body = _json(response)
    equals(response, path, expected)
    positions = [i["position"] for i in body.get("items", [])]
    assert positions == list(range(1, len(positions) + 1)), f"positions must be 1..n without gaps: {positions}"


def contiguous(response: Any) -> None:
    positions = [i["position"] for i in _json(response).get("items", [])]
    assert positions == list(
        range(positions[0] if positions else 1, (positions[0] if positions else 1) + len(positions))
    ), f"positions must be contiguous: {positions}"


def etag_changed(response: Any, previous: str) -> None:
    """After a write the playlist's ``ETag`` differs from the one sent."""
    now = response.headers.get("ETag")
    assert now, "the response must carry an ETag"
    assert now != previous, f"ETag must change after a write; still {now}"


# --------------------------------------------------------------------------------------------- jwt


def _b64(part: str) -> dict[str, Any]:
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def jwt_claims(response: Any, username: str, ttl: int | str = 900) -> None:
    """T-AUTH-01-H4: decode the access token (no signature check) and check header and claims."""
    token = _json(response)["access_token"]
    parts = token.split(".")
    assert len(parts) == 3, f"a JWT has three parts: {token[:40]}…"
    header, claims = _b64(parts[0]), _b64(parts[1])
    assert header.get("alg") == "HS256", f"alg must be HS256: {header}"
    missing = [c for c in ("sub", "iss", "aud", "iat", "nbf", "exp", "jti") if c not in claims]
    assert not missing, f"claims missing: {missing} in {claims}"
    assert claims["exp"] - claims["iat"] == int(ttl), f"exp − iat must be {ttl}: {claims}"
    assert claims.get("preferred_username") == username, f"preferred_username must be {username}: {claims}"


def is_jwt(response: Any, path: str = "access_token") -> None:
    token = _search(path, _json(response))
    pattern = r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$"
    assert isinstance(token, str) and re.match(pattern, token), f"{path} must be a JWT, was {token!r}"
