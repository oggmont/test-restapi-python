"""One HTTP client for the Python side of the suite (fixtures, setup and cleanup).

Tavern sends the requests of the YAML tests itself; both paths run :func:`invariants.check` on
every response (the Tavern side through the ``pytest_tavern_beta_after_every_response`` hook).
"""

from __future__ import annotations

from typing import Any

import requests

from . import invariants
from .config import Settings

_UNSET: Any = object()


class ApiError(AssertionError):
    """A setup or cleanup request got an answer the fixture didn't expect."""


class ApiClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = settings.base_url
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "runlist-api-tests"})

    def send(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json: Any = _UNSET,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        check_contract: bool = True,
    ) -> requests.Response:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        sent_headers = dict(headers or {})
        if token:
            sent_headers["Authorization"] = f"Bearer {token}"
        kwargs: dict[str, Any] = {"headers": sent_headers, "params": params, "timeout": self.settings.timeout_s}
        if json is not _UNSET:
            kwargs["json"] = json
        response = self.session.request(method, url, **kwargs)
        if check_contract:
            invariants.check(response)
        return response

    def close(self) -> None:
        self.session.close()


def expect(response: requests.Response, *statuses: int) -> requests.Response:
    """Return ``response`` if its status is one of ``statuses``, else raise :class:`ApiError`."""
    if response.status_code not in statuses:
        request = response.request
        raise ApiError(
            f"{request.method} {request.url} answered {response.status_code}, expected "
            f"{' or '.join(map(str, statuses))}: {response.text[:800]}"
        )
    return response
