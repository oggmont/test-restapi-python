"""X-01, X-02, X-08, X-09: the data-driven cross-cutting tests (API-Test-Design.md §10).

Plain pytest rather than Tavern YAML: their paths are templates over the run's data
(``/playlists/{pl_public}/tracks``), and Tavern formats a parametrized value only once. They use the
same client, contract checks (every response) and verification functions as the YAML tests.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace

import pytest
from requests import Response

from runlist_tests import verify
from runlist_tests.api import Api
from runlist_tests.config import Settings
from runlist_tests.data import RunData, TestUser
from runlist_tests.inventory import PAGED_LISTS, PROTECTED, PUBLIC, Endpoint, PagedList


def _send(api: Api, endpoint: Endpoint, token: str) -> Response:
    return api.client.send(endpoint.method, endpoint.path, headers={"Authorization": f"Bearer {token}"})


def _invalid_token(response: Response) -> None:
    assert response.status_code == 401, f"{response.request.method} {response.request.url}: {response.status_code}"
    assert response.json()["error"]["code"] == "invalid_token", response.text
    verify.header_contains(response, "WWW-Authenticate", "invalid_token")


# ---------------------------------------------------------------------------------------- X-01/02


@pytest.mark.case("X-01")
@pytest.mark.parametrize("endpoint", PROTECTED, ids=str)
def test_x01_bad_token_on_every_protected_endpoint(api: Api, endpoint: Endpoint, bad_token: str) -> None:
    """X-01 (U2): ``Authorization: Bearer not-a-jwt`` → ``401 invalid_token``."""
    _invalid_token(_send(api, endpoint, bad_token))


@pytest.mark.case("X-01")
@pytest.mark.parametrize("endpoint", PROTECTED, ids=str)
def test_x01_tampered_token_on_every_protected_endpoint(api: Api, endpoint: Endpoint, tampered_token: str) -> None:
    """X-01 (U3): a valid token with its signature changed → ``401 invalid_token``."""
    _invalid_token(_send(api, endpoint, tampered_token))


@pytest.mark.case("X-02")
@pytest.mark.parametrize("endpoint", PUBLIC, ids=str)
def test_x02_bad_token_on_every_public_endpoint(api: Api, endpoint: Endpoint, bad_token: str) -> None:
    """X-02 (Q-T-08, closed): a token that is sent is always checked, even where none is needed."""
    _invalid_token(_send(api, endpoint, bad_token))


# -------------------------------------------------------------------------------------------- X-08


def _path(paged: PagedList, data: RunData) -> str:
    names = SimpleNamespace(catalog=data.catalog, owner=data.owner, stranger=data.stranger, pl_public=data.pl_public)
    return paged.path.format(**vars(names))


def _fetch(api: Api, data: RunData, paged: PagedList, query: str) -> Response:
    path = _path(paged, data)
    path += ("&" if "?" in path else "?") + query if query else ""
    token = getattr(data, paged.caller).token if paged.caller else None
    return api.client.send("GET", path, token=token)


@pytest.mark.case("X-08")
@pytest.mark.parametrize("paged", PAGED_LISTS, ids=str)
def test_x08_defaults(api: Api, run_data: RunData, paged: PagedList) -> None:
    """X-08 no parameters: ``limit`` 20, ``offset`` 0."""
    r = _fetch(api, run_data, paged, "")
    assert r.status_code == 200, r.text
    verify.paged(r, 20, 0)


@pytest.mark.case("X-08")
@pytest.mark.parametrize("paged", PAGED_LISTS, ids=str)
def test_x08_limit_100_is_accepted(api: Api, run_data: RunData, paged: PagedList) -> None:
    r = _fetch(api, run_data, paged, "limit=100")
    assert r.status_code == 200, r.text
    verify.paged(r, 100, 0)


@pytest.mark.case("X-08")
@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
@pytest.mark.parametrize("paged", PAGED_LISTS, ids=str)
def test_x08_out_of_range(api: Api, run_data: RunData, paged: PagedList, query: str) -> None:
    r = _fetch(api, run_data, paged, query)
    assert r.status_code == 422, f"{query}: {r.status_code} {r.text}"
    assert r.json()["error"]["code"] == "validation_failed", r.text


@pytest.mark.case("X-08")
@pytest.mark.known_issue("F-03")
@pytest.mark.parametrize("paged", PAGED_LISTS, ids=str)
def test_x08_limit_of_the_wrong_type(api: Api, run_data: RunData, paged: PagedList) -> None:
    """X-08 ``limit=abc`` → ``400 bad_request`` (API-Design.md, Pagination)."""
    r = _fetch(api, run_data, paged, "limit=abc")
    assert r.status_code == 400, f"limit=abc: {r.status_code} {r.text}"


# -------------------------------------------------------------------------------------------- X-09


def _seconds(ttl: str) -> int:
    m = re.fullmatch(r"(\d+)\s*([smh]?)", ttl.strip())
    if not m:
        raise ValueError(f"APP_JWT_ACCESS_TOKEN_TTL={ttl!r}: use 30s, 1m or 2h")
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


@pytest.mark.case("X-09")
@pytest.mark.p3
def test_x09_expired_access_token(settings: Settings, api: Api, fresh: TestUser) -> None:
    """X-09 / U5: run the API with ``APP_JWT_ACCESS_TOKEN_TTL=1m``, wait past expiry, ``GET /me``."""
    if not settings.access_token_ttl:
        pytest.skip("Set APP_JWT_ACCESS_TOKEN_TTL (shorter than 15m) here and in the API to run X-09")
    wait = _seconds(settings.access_token_ttl)
    if wait > 300:
        pytest.skip(f"APP_JWT_ACCESS_TOKEN_TTL={settings.access_token_ttl} is too long to wait for")
    token = api.auth.login(fresh.username, fresh.password)["access_token"]
    time.sleep(wait + 5)
    r = api.client.send("GET", "/me", token=token)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "invalid_token", r.text
