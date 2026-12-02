"""The suite's own self-tests: no API needed (``make framework``, ``pytest -m framework``).

They pin down the guarantees every API test relies on: the dev-only guard, the contract checks run
on every response, the JSON Schemas, and the verification functions the YAML files call.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
import requests

from runlist_tests import invariants, schemas, verify
from runlist_tests.config import NotDevError, Settings, assert_dev
from runlist_tests.data import Text
from runlist_tests.inventory import ENDPOINTS, PAGED_LISTS, PROTECTED, PUBLIC
from runlist_tests.plugin import CASE_ID


def response(body: object = None, status: int = 200, headers: dict[str, str] | None = None) -> requests.Response:
    """A ``requests.Response`` without a network."""
    r = requests.Response()
    r.status_code = status
    r._content = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    r.headers.update({"Content-Type": "application/json"} if body is not None else {})
    r.headers.update(headers or {})
    r.request = requests.Request("GET", "http://localhost:8081/api/v1/x").prepare()
    return r


# ------------------------------------------------------------------------------------ dev only


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8081/api/v1",
        "http://127.0.0.1:8081/api/v1",
        "http://[::1]:8081/api/v1",
        "http://host.docker.internal:8081/api/v1",
    ],
)
def test_dev_hosts_are_allowed(url: str) -> None:
    assert_dev(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://runlist-api-123456789012.us-central1.run.app/api/v1",  # prod (Cloud Run)
        "http://10.0.0.5:8080/api/v1",  # a private network address
        "http://localhost.evil.example/api/v1",
        "ftp://localhost/api/v1",
        "localhost:8081/api/v1",
    ],
)
def test_anything_else_is_refused(url: str) -> None:
    with pytest.raises(NotDevError, match="never runs against prod"):
        assert_dev(url)


def test_settings_refuse_a_prod_base_url(tmp_path: Path) -> None:
    with pytest.raises(NotDevError):
        Settings.load(env={"BASE_URL": "https://runlist.example.com/api/v1"}, dotenv=tmp_path / "none")


def test_environment_wins_over_dotenv(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("BASE_URL=http://127.0.0.1:9999/api/v1\nAPP_ADMIN_USERNAME=from-file\nAPP_ADMIN_PASSWORD=pw\n")
    s = Settings.load(env={"APP_ADMIN_USERNAME": "from-env"}, dotenv=dotenv)
    assert s.base_url == "http://127.0.0.1:9999/api/v1"
    assert s.admin_username == "from-env"
    assert s.has_admin


def test_the_admin_password_is_never_printed(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("APP_ADMIN_USERNAME=a\nAPP_ADMIN_PASSWORD=s3cr3t-value\n")
    assert "s3cr3t-value" not in repr(Settings.load(env={}, dotenv=dotenv))


# ---------------------------------------------------------------------------------- invariants


def test_a_valid_response_passes() -> None:
    body = {"user_id": 1, "created_at": "2026-12-01T08:51:43.028996Z", "track": {"duration": "4:20"}}
    assert invariants.violations(200, {"Content-Type": "application/json", "ETag": '"3"'}, json.dumps(body)) == []


@pytest.mark.parametrize(
    ("status", "headers", "body", "rule"),
    [
        (204, {}, "{}", "204 must have no body"),
        (404, {"Content-Type": "application/json"}, "", "error envelope"),
        (404, {"Content-Type": "application/json"}, '{"message": "x"}', "error envelope"),
        (403, {"Content-Type": "text/plain"}, "Invalid CORS request", "Content-Type must be application/json"),
        (200, {"Content-Type": "application/json"}, '{"password": "x"}', "secret field"),
        (200, {"Content-Type": "application/json"}, '{"a": {"password_hash": "x"}}', "secret field"),
        (200, {"Content-Type": "application/json"}, '{"created_at": "2026-12-01 08:51"}', "GEN-05"),
        (200, {"Content-Type": "application/json"}, '{"items": [{"duration": "260"}]}', "GEN-07"),
        (200, {"Content-Type": "application/json", "ETag": 'W/"3"'}, "{}", "ETag"),
    ],
)
def test_each_rule_is_enforced(status: int, headers: dict[str, str], body: str, rule: str) -> None:
    found = invariants.violations(status, headers, body)
    assert any(rule in v for v in found), found


def test_406_has_no_envelope_to_check() -> None:
    assert invariants.violations(406, {}, "") == []


def test_a_violation_fails_with_the_request_in_the_message() -> None:
    with pytest.raises(invariants.ContractViolation, match=r"GET http://localhost:8081/api/v1/x → 200"):
        invariants.check(response({"auth_subject": "x"}))


# ------------------------------------------------------------------------------------- schemas


@pytest.mark.parametrize("name", schemas.names())
def test_every_schema_is_valid_draft_2020_12(name: str) -> None:
    schemas.validator(name)  # check_schema + every $ref resolves through the registry


def test_the_error_envelope_schema() -> None:
    schemas.validate("error", {"error": {"code": "not_found", "message": "Nothing here."}})
    assert schemas.errors("error", {"error": {"code": "Not-Found", "message": ""}})


def test_an_unknown_schema_is_an_error() -> None:
    with pytest.raises(ValueError, match="Unknown schema"):
        schemas.validator("no-such-shape")


# -------------------------------------------------------------------------------------- verify


def test_invalid_fields_accepts_indexed_and_nested_names() -> None:
    r = response(
        {
            "error": {
                "code": "validation_failed",
                "message": "x",
                "details": [{"field": "track_ids[0]", "message": "x"}, {"field": "name", "message": "x"}],
            }
        },
        422,
    )
    verify.invalid_fields(r, ["track_ids", "name"], code="validation_failed")
    with pytest.raises(AssertionError, match="description"):
        verify.invalid_fields(r, ["description"])


def test_sorting_ignores_accents_and_case() -> None:
    verify.sorted_by(response({"items": [{"name": "alpha"}, {"name": "Beta"}, {"name": "Ébano"}]}))
    with pytest.raises(AssertionError):
        verify.sorted_by(response({"items": [{"name": "Ébano"}, {"name": "alpha"}]}))


def test_track_order_requires_contiguous_positions() -> None:
    items = [{"position": 1, "track": {"track_id": 7}}, {"position": 3, "track": {"track_id": 8}}]
    with pytest.raises(AssertionError, match="without gaps"):
        verify.track_order(response({"items": items}), ["7", "8"])


def test_item_has_matches_nulls_and_booleans() -> None:
    r = response({"items": [{"playlist_id": 5, "last_added_at": None, "is_favorite": True}]})
    verify.item_has(r, where={"playlist_id": "5"}, has={"last_added_at": "null", "is_favorite": "true"})
    with pytest.raises(AssertionError):
        verify.item_has(r, where={"playlist_id": "5"}, has={"is_favorite": "false"})


def test_paged_checks_the_echoes_and_the_bounds() -> None:
    verify.paged(response({"items": [1, 2], "limit": 20, "offset": 0, "total": 2}))
    with pytest.raises(AssertionError, match="total"):
        verify.paged(response({"items": [1, 2], "limit": 20, "offset": 0, "total": 1}))


def test_jwt_claims_are_decoded_without_a_signature_check() -> None:
    def b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    claims = {
        "sub": "s",
        "iss": "i",
        "aud": "a",
        "iat": 100,
        "nbf": 100,
        "exp": 1000,
        "jti": "j",
        "preferred_username": "t.f1",
    }
    token = f"{b64({'alg': 'HS256'})}.{b64(claims)}.sig"
    verify.jwt_claims(response({"access_token": token}), username="t.f1", ttl=900)
    with pytest.raises(AssertionError, match="exp − iat"):
        verify.jwt_claims(response({"access_token": token}), username="t.f1", ttl=60)


def test_delta_and_differs() -> None:
    verify.delta(response({"follower_count": 4}), "follower_count", before="5", by=-1)
    verify.differs(response({"refresh_token": "new"}), "refresh_token", "old")
    with pytest.raises(AssertionError):
        verify.differs(response({"refresh_token": "same"}), "refresh_token", "same")


# ------------------------------------------------------------------------------- data, inventory


def test_text_lengths() -> None:
    text = Text()
    assert len(text.x121) == 121
    assert len(text.e37) == 37
    assert len(text.e37.encode()) == 74
    assert text.ids101.split(",")[-1] == "101"


def test_the_inventory_matches_section_8() -> None:
    assert len(ENDPOINTS) == 74
    assert len({e.id for e in ENDPOINTS}) == 74
    assert len(PROTECTED) + len(PUBLIC) == 74
    assert len(PAGED_LISTS) == 15


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("T-PL-01-H1 create", ("T-PL-01", "H", "1")),
        ("T-PL-02-N2b private", ("T-PL-02", "N", "2")),
        ("T-ADMU-01-F1 x", ("T-ADMU-01", "F", "1")),
        ("X-08 paging", None),
    ],
)
def test_case_ids_are_parsed_from_test_names(name: str, expected: tuple[str, str, str] | None) -> None:
    m = CASE_ID.match(name)
    assert m
    if expected:
        assert (m.group("endpoint"), m.group("letter"), m.group("num")) == expected
    else:
        assert m.group("cross") == "X-08"
