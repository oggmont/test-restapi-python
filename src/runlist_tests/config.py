"""Settings, and the guarantee that the suite only ever reaches the local dev stack.

Values are read from the environment first, then from ``.env`` at the repo root, then defaults.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE_URL = "http://localhost:8081/api/v1"

#: The only hosts the suite talks to. ``host.docker.internal`` exists so that ``act`` (the GitHub
#: workflow run locally in a container) can reach the developer's own dev stack.
DEV_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal"})

#: Access tokens live 15 minutes; fixture users log in again after this many seconds (§3 rule 8).
TOKEN_MAX_AGE_S = 12 * 60


class NotDevError(RuntimeError):
    """``BASE_URL`` points somewhere other than the local dev stack."""


def assert_dev(base_url: str) -> None:
    """Refuse any URL that isn't the local dev stack (API-Test-Design.md §2). Never bypass this."""
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or parts.hostname not in DEV_HOSTS:
        raise NotDevError(
            f"Refusing to run: BASE_URL={base_url!r} is not the local dev stack. "
            f"Allowed hosts: {', '.join(sorted(DEV_HOSTS))}. The suite never runs against prod."
        )


@dataclass(frozen=True)
class Settings:
    base_url: str
    admin_username: str | None = None
    admin_password: str | None = field(default=None, repr=False)  # never printed
    #: Set only when the API runs with the same short TTL (enables X-09 and U5).
    access_token_ttl: str | None = None
    timeout_s: float = 20.0

    @property
    def has_admin(self) -> bool:
        return bool(self.admin_username and self.admin_password)

    @classmethod
    def load(cls, env: Mapping[str, str] | None = None, dotenv: Path | None = None) -> Settings:
        env = os.environ if env is None else env
        path = dotenv or ROOT / ".env"
        file_values = {k: v for k, v in dotenv_values(path).items() if v is not None} if path.is_file() else {}

        def get(name: str, default: str | None = None) -> str | None:
            value = env.get(name) or file_values.get(name) or default
            return value.strip() if value and value.strip() else None

        settings = cls(
            base_url=(get("BASE_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL).rstrip("/"),
            admin_username=get("APP_ADMIN_USERNAME"),
            admin_password=get("APP_ADMIN_PASSWORD"),
            access_token_ttl=get("APP_JWT_ACCESS_TOKEN_TTL"),
        )
        assert_dev(settings.base_url)
        return settings

    @property
    def origin(self) -> str:
        """``http://localhost:8081``: the base URL without the ``/api/v1`` path."""
        parts = urlsplit(self.base_url)
        return f"{parts.scheme}://{parts.netloc}"
