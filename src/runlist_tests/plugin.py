"""The pytest plugin that turns Tavern YAML files into the Runlist API suite.

- **Dev only**: :func:`pytest_configure` loads the settings and refuses to start unless
  ``BASE_URL``'s host is local (``config.assert_dev``).
- **Fixtures**: the design's placeholders (``{run}``, ``{pw}``, ``{missing}``…) are autouse
  fixtures, so every YAML file can use them; run data (``owner``, ``pl_public``, ``catalog``…) and
  fresh data (``fresh``, ``pl_fresh``…) are named in a test's ``usefixtures``.
- **Tags from the case ID**: ``T-PL-01-H1`` gets ``happy`` and ``p1``; ``…-L1`` gets ``limit`` and
  ``p3``; the folder gives the area. YAML only lists what the ID can't tell (``p3``, ``serial``…).
- **Known issues**: ``known_issue("F-03")`` marks a case where the API differs from the design
  (docs/FINDINGS.md). It runs as a strict ``xfail``: it doesn't fail the run, and it fails as
  XPASS once the API is fixed, so the mark gets removed. ``--known-issues=fail`` makes them fail.
- **Contract checks on every response** through Tavern's ``after_every_response`` hook.
"""

from __future__ import annotations

import logging
import os
import platform
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from filelock import FileLock

from . import invariants
from .api import Api
from .config import ROOT, NotDevError, Settings
from .data import (
    BAD_TOKEN,
    MISSING_ID,
    STALE_ETAG,
    Account,
    Catalog,
    CatalogRow,
    FavoritesAtLimit,
    Fresh,
    PlaylistRef,
    RunData,
    TestUser,
    Text,
    new_run_id,
)
from .http import ApiClient, expect
from .inventory import ENDPOINTS

log = logging.getLogger("runlist_tests")

FINDINGS_URL = "https://github.com/oggmont/test-restapi-python/blob/main/docs/FINDINGS.md#{}"
CASE_ID = re.compile(r"^(?P<endpoint>T-[A-Z]+-\d+)-(?P<letter>[A-Z])(?P<num>\d+)[a-z]?\b|^(?P<cross>X-\d+)[a-z]?\b")
CATEGORY = {
    "H": "happy",
    "U": "unauth",
    "I": "invalid",
    "E": "empty",
    "N": "notfound",
    "F": "forbidden",
    "P": "precondition",
    "C": "conflict",
    "L": "limit",
}
SEVERITY = {"p1": "critical", "p2": "normal", "p3": "minor"}
AREAS = (
    "auth",
    "account",
    "users",
    "playlists",
    "tracks",
    "collaborators",
    "library",
    "follows",
    "catalog",
    "search",
    "reference",
    "admin",
    "cross",
    "framework",
)
SETTINGS = pytest.StashKey[Settings]()
FEATURES = {e.id: f"{e.id} {e.method} {e.path.split('?')[0]}" for e in ENDPOINTS}


# -------------------------------------------------------------------------------------- options


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("runlist", "Runlist API tests")
    group.addoption(
        "--admin",
        action="store_true",
        default=False,
        help="Also run the opt-in admin tests (need APP_ADMIN_PASSWORD; leave catalog rows in the dev DB).",
    )
    group.addoption(
        "--known-issues",
        choices=("xfail", "fail"),
        default=os.environ.get("KNOWN_ISSUES", "xfail"),
        help="xfail (default): known API differences don't fail the run; fail: they do.",
    )


def pytest_configure(config: pytest.Config) -> None:
    try:
        settings = Settings.load()
    except NotDevError as e:
        raise pytest.UsageError(str(e)) from None
    config.stash[SETTINGS] = settings


def pytest_report_header(config: pytest.Config) -> list[str]:
    s = config.stash[SETTINGS]
    return [
        f"runlist: BASE_URL={s.base_url} (dev only)",
        f"runlist: admin tests {'enabled' if config.getoption('--admin') else 'excluded (use --admin)'}, "
        f"known issues → {config.getoption('--known-issues')}",
    ]


# ----------------------------------------------------------------------------------- collection


@pytest.hookimpl(tryfirst=True)  # before pytest's -m deselection, so derived tags can be selected
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    run_admin = config.getoption("--admin")
    known_as_xfail = config.getoption("--known-issues") == "xfail"
    kept, dropped = [], []
    for item in items:
        _derive_tags(item)
        if item.get_closest_marker("admin") and not run_admin:
            dropped.append(item)
            continue
        for mark in item.iter_markers("known_issue"):
            finding = mark.args[0] if mark.args else "?"
            item.add_marker(pytest.mark.allure_link(FINDINGS_URL.format(finding), link_type="issue", name=finding))
            item.add_marker(pytest.mark.allure_label("known-issue", label_type="tag"))
            if known_as_xfail:
                item.add_marker(
                    pytest.mark.xfail(reason=f"{finding}: known API difference (docs/FINDINGS.md)", strict=True)
                )
        kept.append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = kept


def _derive_tags(item: pytest.Item) -> None:
    case = item.get_closest_marker("case")
    name = case.args[0] if case else getattr(item, "name", "")
    area = next((p for p in Path(str(item.path)).parts[::-1] if p in AREAS), None)
    if area:
        item.add_marker(area)
        item.add_marker(pytest.mark.allure_label(area.capitalize(), label_type="epic"))
    m = CASE_ID.match(name)
    if not m:
        return
    explicit_priority = next((p for p in SEVERITY if item.get_closest_marker(p)), None)
    if m.group("cross"):
        feature, priority = "Cross-cutting (§10)", explicit_priority or "p2"
    else:
        letter = m.group("letter")
        feature = FEATURES.get(m.group("endpoint"), m.group("endpoint"))
        item.add_marker(CATEGORY[letter])
        item.add_marker(pytest.mark.allure_label(CATEGORY[letter], label_type="story"))
        default = "p1" if (letter, m.group("num")) == ("H", "1") else "p3" if letter == "L" else "p2"
        priority = explicit_priority or default
    if not explicit_priority:
        item.add_marker(priority)
    item.add_marker(pytest.mark.allure_label(feature, label_type="feature"))
    item.add_marker(pytest.mark.allure_label(SEVERITY[priority], label_type="severity"))


# ---------------------------------------------------------------------------------- tavern hooks


def pytest_tavern_beta_after_every_response(expected, response) -> None:  # noqa: ANN001 - Tavern's signature
    """§6 and X-12 on every response of every Tavern test."""
    invariants.check(response)


def pytest_tavern_beta_before_every_request(request_args) -> None:  # noqa: ANN001
    request_args.setdefault("timeout", 20)


SECRET_ENV = re.compile(r"PASSWORD|SECRET|TOKEN|KEY|CREDENTIAL", re.IGNORECASE)


def pytest_tavern_beta_before_every_test_run(test_dict, variables) -> None:  # noqa: ANN001
    """Tavern exposes the environment as ``tavern.env_vars`` and prints every variable when a
    format key is missing; drop secret-looking ones so a typo in a YAML file can't leak them."""
    env_vars = (variables.get("tavern") or {}).get("env_vars") or {}
    for name in [n for n in env_vars if SECRET_ENV.search(n)]:
        del env_vars[name]


# --------------------------------------------------------------------- placeholders (autouse, no API)


@pytest.fixture(scope="session")
def settings(pytestconfig: pytest.Config) -> Settings:
    return pytestconfig.stash[SETTINGS]


@pytest.fixture(scope="session", autouse=True)
def base_url(settings: Settings) -> str:
    """``{base_url}``: ``http://localhost:8081/api/v1`` (or the dev ``BASE_URL``)."""
    return settings.base_url


@pytest.fixture(scope="session", autouse=True)
def origin(settings: Settings) -> str:
    """``{origin}``: the base URL without ``/api/v1`` (X-04 version paths, X-11 CORS)."""
    return settings.origin


@pytest.fixture(scope="session", autouse=True)
def run() -> str:
    """``{run}``: 6 random hex characters, new for each run (and each xdist worker)."""
    return new_run_id()


@pytest.fixture(scope="session", autouse=True)
def pw(run: str) -> str:
    """``{pw}``: every fixture and fresh user's password."""
    return f"Test-pass-{run}"


@pytest.fixture(scope="session", autouse=True)
def missing(run: str) -> str:
    """``{missing}``: a slug or username that doesn't exist."""
    return f"missing-{run}"


@pytest.fixture(scope="session", autouse=True)
def missing_id() -> int:
    """``{missing_id}``: a numeric ID that doesn't exist."""
    return MISSING_ID


@pytest.fixture(scope="session", autouse=True)
def stale() -> str:
    """``{stale}``: an ``If-Match`` that doesn't match the current version (P1)."""
    return STALE_ETAG


@pytest.fixture(scope="session", autouse=True)
def bad_token() -> str:
    """``{bad_token}``: ``not-a-jwt`` (U2)."""
    return BAD_TOKEN


@pytest.fixture(scope="session", autouse=True)
def text() -> Text:
    """``{text.x121}``: 121 × ``x``; ``{text.e37}``: 37 × ``é``; ``{text.space3}``: 3 spaces."""
    return Text()


# ------------------------------------------------------------------------------- run data (API)


@pytest.fixture(scope="session")
def api(settings: Settings) -> Iterator[Api]:
    client = ApiClient(settings)
    yield Api(client)
    client.close()


@pytest.fixture(scope="session")
def run_data(api: Api, run: str, settings: Settings, pytestconfig: pytest.Config) -> Iterator[RunData]:
    """§4.5: created before the first test that needs it, deleted after the last test."""
    data = RunData.create(api, run)
    _write_allure_environment(pytestconfig, settings, run)
    yield data
    data.close()


@pytest.fixture(scope="session")
def catalog(run_data: RunData) -> Catalog:
    return run_data.catalog


@pytest.fixture(scope="session")
def owner(run_data: RunData) -> TestUser:
    """``t{run}.owner``: owns the three fixture playlists."""
    return run_data.owner


@pytest.fixture(scope="session")
def editor(run_data: RunData) -> TestUser:
    """``t{run}.editor``: editor on ``pl_shared``; follows owner (first)."""
    return run_data.editor


@pytest.fixture(scope="session")
def viewer(run_data: RunData) -> TestUser:
    """``t{run}.viewer``: viewer on ``pl_shared``."""
    return run_data.viewer


@pytest.fixture(scope="session")
def stranger(run_data: RunData) -> TestUser:
    """``t{run}.stranger``: no relation to any fixture playlist; follows owner (after editor)."""
    return run_data.stranger


@pytest.fixture(scope="session")
def pl_private(run_data: RunData) -> PlaylistRef:
    """``Hidden {run}``: private, no favorites, ``{t1}``, ``{t2}``, ``{t3}``."""
    return run_data.pl_private


@pytest.fixture(scope="session")
def pl_public(run_data: RunData) -> PlaylistRef:
    """``Shown {run}``: public (the owner's favorite), ``{t1}``, ``{t2}``, ``{t3}``."""
    return run_data.pl_public


@pytest.fixture(scope="session")
def pl_shared(run_data: RunData) -> PlaylistRef:
    """``Shared {run}``: private, with editor (editor) and viewer (viewer)."""
    return run_data.pl_shared


@pytest.fixture
def tampered_token(owner: TestUser) -> str:
    """``{tampered_token}``: the owner's valid token with its last 4 characters changed (U3)."""
    token = owner.token
    tail = "".join("A" if c != "A" else "B" for c in token[-4:])
    return token[:-4] + tail


@pytest.fixture(scope="session")
def admin(api: Api, settings: Settings) -> TestUser:
    """The seed's super user (``APP_ADMIN_USERNAME``, role ``admin``). Skips without credentials."""
    if not settings.has_admin:
        pytest.skip("Set APP_ADMIN_USERNAME and APP_ADMIN_PASSWORD (as in the API's .env) to run the admin tests")
    return TestUser.login(api, settings.admin_username, settings.admin_password)


@pytest.fixture
def admin_artist(admin: TestUser, run_data: RunData) -> CatalogRow:
    """A new artist ``Test Artist {run} <n>`` (stays in the dev DB until ``make stack-reset``)."""
    name = f"Test Artist {run_data.run} {run_data.next_number()}"
    body = {"name": name, "artist_type": "group", "country_code": "MX"}
    created = expect(admin.api.client.send("POST", "/admin/artists", token=admin.token, json=body), 201).json()
    return CatalogRow(created["artist_id"], name, created["slug"])


@pytest.fixture
def admin_album(admin: TestUser, admin_artist: CatalogRow, catalog: Catalog, run_data: RunData) -> CatalogRow:
    """A new studio album of ``admin_artist`` with Rock as its primary genre."""
    title = f"Test Album {run_data.run} {run_data.next_number()}"
    body = {
        "title": title,
        "artist_id": admin_artist.id,
        "album_type": "studio",
        "release_date": "2003-11-17",
        "artists": [{"artist_id": admin_artist.id, "role": "main"}],
        "genres": [{"genre_id": catalog.genre_id, "is_primary": True}],
    }
    created = expect(admin.api.client.send("POST", "/admin/albums", token=admin.token, json=body), 201).json()
    return CatalogRow(created["album_id"], title, created.get("slug"))


@pytest.fixture
def curator(admin: TestUser, fresh: TestUser) -> TestUser:
    """``fresh``, promoted to ``curator`` by the admin (the role is read on every request)."""
    r = admin.api.client.send("PUT", f"/admin/users/{fresh}/role", token=admin.token, json={"role": "curator"})
    expect(r, 200)
    return fresh


# ------------------------------------------------------------------------------ fresh (per test)


@pytest.fixture
def make(run_data: RunData) -> Iterator[Fresh]:
    """The factory behind every function-scoped fixture; deletes what it made after the test."""
    fresh = Fresh(run_data)
    yield fresh
    fresh.close()


@pytest.fixture
def fresh(make: Fresh) -> TestUser:
    """``t{run}.f<n>``: a new user for one test (exact counts, empty lists, limits)."""
    return make.user()


@pytest.fixture
def fresh2(make: Fresh) -> TestUser:
    """A second fresh user."""
    return make.user()


@pytest.fixture
def fresh_full(make: Fresh) -> TestUser:
    """A fresh user who already owns 20 playlists: the limit (T-PL-01-L2, T-PL-08-L1)."""
    return make.user_with_playlists(20)


@pytest.fixture
def sweep(make: Fresh) -> Iterator[None]:
    """After the test, delete every playlist the fixture users own beyond the run's three. For
    tests that create or copy through the endpoint under test. List it first in ``usefixtures``."""
    yield
    make.sweep()


@pytest.fixture
def pl_own(make: Fresh, fresh: TestUser) -> PlaylistRef:
    """``P``: a new private playlist of ``fresh`` (T-FOL-01, T-FOL-02)."""
    return make.playlist(fresh, [])


@pytest.fixture
def full(make: Fresh) -> FavoritesAtLimit:
    """A fresh user at the 5-favorite limit, plus a 6th private playlist ``Q`` (``full.spare``)."""
    return make.at_favorite_limit()


@pytest.fixture
def fresh_cab(make: Fresh) -> TestUser:
    """A fresh user with favorites named ``c``, ``A``, ``b``, favorited in that order (T-FOL-08)."""
    return make.favorited_in_order("c", "A", "b")


@pytest.fixture
def artist_lock(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Held by every test that changes artist follows: an artist's ``follower_count`` is shared by
    all xdist workers, so the before/after case (``serial``) must not interleave with them. List it
    first in ``usefixtures`` so it's released after the test's users are deleted."""
    shared = tmp_path_factory.getbasetemp().parent  # common to all workers of one run
    with FileLock(str(shared / "artist-follows.lock"), timeout=300):
        yield


@pytest.fixture
def account(make: Fresh) -> Account:
    """Credentials for a sign-up the test sends itself; deleted after the test if it was created."""
    return make.signup()


@pytest.fixture
def account2(make: Fresh) -> Account:
    return make.signup()


@pytest.fixture
def pl_fresh(make: Fresh) -> PlaylistRef:
    """§9.5 ``pl_fresh``: owner's private playlist, editor as editor, viewer as viewer, ``{t1}``–``{t3}``."""
    return make.shared_playlist()


@pytest.fixture
def pl_fresh5(make: Fresh, catalog: Catalog) -> PlaylistRef:
    """``pl_fresh`` holding ``{t1}``…``{t5}`` (T-PLT-04)."""
    return make.shared_playlist(catalog.tracks)


@pytest.fixture
def pl_dup(make: Fresh, catalog: Catalog) -> PlaylistRef:
    """``pl_fresh`` holding ``{t1}``, ``{t2}``, ``{t1}``, ``{t3}`` (T-PLT-06)."""
    return make.shared_playlist([catalog.t1, catalog.t2, catalog.t1, catalog.t3])


@pytest.fixture
def pl_fresh_public(make: Fresh, owner: TestUser) -> PlaylistRef:
    """``pl_fresh`` made public by the owner's favorite."""
    return make.favorite(owner, make.shared_playlist())


@pytest.fixture
def pl_full(make: Fresh, catalog: Catalog) -> PlaylistRef:
    """``pl_fresh`` holding 20 tracks: the limit."""
    return make.shared_playlist(catalog.t_20)


@pytest.fixture
def pl_18(make: Fresh, catalog: Catalog) -> PlaylistRef:
    """``pl_fresh`` holding 18 tracks."""
    return make.shared_playlist(catalog.t_many[:18])


@pytest.fixture
def editor_playlist(make: Fresh, editor: TestUser) -> PlaylistRef:
    """A playlist the fixture editor owns (so ``?role=owner`` has something to filter)."""
    return make.playlist(editor)


@pytest.fixture
def pl_empty(make: Fresh, owner: TestUser) -> PlaylistRef:
    """A private playlist of the owner with no tracks."""
    return make.playlist(owner, [])


# --------------------------------------------------------------------------------------- report


def _write_allure_environment(config: pytest.Config, settings: Settings, run: str) -> None:
    alluredir = getattr(config.option, "allure_report_dir", None)
    if not alluredir:
        return
    path = Path(alluredir if os.path.isabs(alluredir) else ROOT / alluredir)
    path.mkdir(parents=True, exist_ok=True)
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    (path / "environment.properties").write_text(
        f"Base.URL={settings.base_url}\nRun.ID={run} ({worker})\n"
        f"Admin.tests={'configured' if settings.has_admin else 'not configured'}\n"
        f"Python={platform.python_version()}\n",
        encoding="utf-8",
    )
