"""Test data (API-Test-Design.md §4): who and what the tests use, and deleting it all again.

- :class:`RunData` is the run's shared, read-only data: four users, three playlists and the catalog
  lookups, created once (per pytest-xdist worker) and deleted after the last test.
- :class:`Fresh` creates what a single test changes (``fresh`` users, ``pl_fresh`` playlists) and
  deletes it right after the test, newest first, whether the test passed or not.

The objects format as the design's placeholders in Tavern YAML: ``{owner}`` is the username,
``{owner.token}`` a valid access token, ``{pl_public}`` the playlist ID, ``{pl_fresh.etag}`` its
*current* ETag (read when the stage is formatted), ``{catalog.t1}`` a track ID.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from .api import Api
from .config import TOKEN_MAX_AGE_S
from .http import ApiError, expect

log = logging.getLogger("runlist_tests")

PLAYLIST_LIMIT = 20
FAVORITE_LIMIT = 5
MISSING_ID = 999999999
STALE_ETAG = '"999999"'
BAD_TOKEN = "not-a-jwt"


def new_run_id() -> str:
    """``{run}``: 6 random lowercase hex characters, new for each run (and each xdist worker)."""
    return secrets.token_hex(3)


# --------------------------------------------------------------------------------------------- users


class TestUser:
    """A user the suite signed up (or the configured admin), logged in.

    ``token`` logs in again before the 15-minute expiry, so long runs never send a stale fixture
    token (§3 rule 8). ``str(user)`` is the username, so ``/users/{owner}`` works in YAML.
    """

    __test__ = False  # not a pytest test class

    def __init__(self, api: Api, username: str, password: str, user_id: int, tokens: dict[str, Any]) -> None:
        self._api = api
        self.username = username
        self.password = password
        self.user_id = user_id
        self._tokens = tokens
        self._logged_in_at = time.monotonic()
        self.deleted = False

    @classmethod
    def sign_up(cls, api: Api, username: str, password: str, **fields: Any) -> TestUser:
        api.account.sign_up(username, password, **fields)
        return cls.login(api, username, password)

    @classmethod
    def login(cls, api: Api, username: str, password: str) -> TestUser:
        tokens = api.auth.login(username, password)
        me = api.client.send("GET", "/me", token=tokens["access_token"])
        return cls(api, username, password, expect(me, 200).json()["user_id"], tokens)

    @property
    def token(self) -> str:
        if time.monotonic() - self._logged_in_at > TOKEN_MAX_AGE_S:
            self.relogin()
        return self._tokens["access_token"]

    @property
    def refresh(self) -> str:
        """The refresh token of the current session."""
        return self._tokens["refresh_token"]

    @property
    def email(self) -> str:
        return f"{self.username}@example.com"

    @property
    def api(self) -> Api:
        return self._api.as_(self)

    def relogin(self) -> TestUser:
        self._tokens = self._api.auth.login(self.username, self.password)
        self._logged_in_at = time.monotonic()
        return self

    def new_session(self) -> dict[str, Any]:
        """Another, independent login (a second session) without touching this one."""
        return self._api.auth.login(self.username, self.password)

    def delete(self) -> bool:
        """``DELETE /me``. True when the account is gone (``401``: deleted already)."""
        if self.deleted:
            return True
        status = self.api.account.delete().status_code
        self.deleted = status in (204, 401)
        return self.deleted

    def __str__(self) -> str:
        return self.username

    def __repr__(self) -> str:
        return f"TestUser({self.username})"


# ----------------------------------------------------------------------------------------- playlists


@dataclass(eq=False)
class PlaylistRef:
    """A playlist the suite created. ``str(ref)`` is its ID: ``/playlists/{pl_public}``."""

    id: int
    name: str
    owner: TestUser
    share_token: str | None = None

    @property
    def etag(self) -> str:
        """The current ETag, read as the owner each time (versions are opaque: never computed)."""
        return self.owner.api.playlists.etag(self.id)

    @property
    def weak_etag(self) -> str:
        """``W/"<version>"``: a weak tag, refused with ``412`` (PL-25, P3)."""
        return f"W/{self.etag}"

    def __str__(self) -> str:
        return str(self.id)


# ------------------------------------------------------------------------------------------- catalog


@dataclass(frozen=True)
class Catalog:
    """Catalog rows the tests use, resolved once per run by stable keys (§4.4): IDs change with
    the seed, slugs don't."""

    album_id: int
    label_slug: str
    tracks: tuple[int, ...]
    song_id: int
    person_id: int
    genre_id: int
    other_genre_id: int
    many: tuple[int, ...]
    band: str = "the-beatles"
    band2: str = "pink-floyd"
    solo: str = "jose-jose"
    album_slug: str = "abbey-road"

    @classmethod
    def resolve(cls, api: Api) -> Catalog:
        album = api.catalog.get(f"/artists/{cls.band}/albums/{cls.album_slug}")
        album_tracks = api.catalog.get(f"/albums/{album['album_id']}/tracks")["items"]
        members = api.catalog.get(f"/artists/{cls.band}/members")["items"]
        person = next((m["person_id"] for m in members if m["name"] == "George Harrison"), None)
        if person is None:
            raise ApiError(f"George Harrison isn't a member of {cls.band}")
        many: list[int] = []
        while len(many) < 21:
            for item in api.catalog.get("/tracks/random", limit=25)["items"]:
                if item["track_id"] not in many:
                    many.append(item["track_id"])
        genres = api.catalog.get("/genres")
        rock = _find_genre(genres, "Rock")
        return cls(
            album_id=album["album_id"],
            label_slug=album["label"]["slug"],
            tracks=tuple(t["track_id"] for t in album_tracks[:5]),
            song_id=album_tracks[1]["song_id"],
            person_id=person,
            genre_id=rock,
            other_genre_id=next(g["genre_id"] for g in genres if g["genre_id"] != rock),
            many=tuple(many[:21]),
        )

    # {t1} Come Together, {t2} Something, …
    t1 = property(lambda self: self.tracks[0])
    t2 = property(lambda self: self.tracks[1])
    t3 = property(lambda self: self.tracks[2])
    t4 = property(lambda self: self.tracks[3])
    t5 = property(lambda self: self.tracks[4])

    @property
    def t123(self) -> list[int]:
        """``[{t1}, {t2}, {t3}]``: the content of every fixture playlist."""
        return list(self.tracks[:3])

    @property
    def t_many(self) -> list[int]:
        """21 distinct track IDs: one more than a playlist may hold."""
        return list(self.many)

    @property
    def t_20(self) -> list[int]:
        return list(self.many[:20])


def _find_genre(nodes: list[dict[str, Any]], name: str) -> int:
    for node in nodes:
        if node["name"] == name:
            return node["genre_id"]
        found = _find_genre(node.get("children") or [], name)
        if found:
            return found
    return 0


# ------------------------------------------------------------------------------------------- cleanup


class Cleanup:
    """A stack of undo actions, run newest first. Best effort: a failure is logged, never raised,
    so cleanup can't fail a test that passed (or hide why it failed)."""

    def __init__(self) -> None:
        self._undo: list[tuple[str, Callable[[], Any]]] = []

    def defer(self, what: str, action: Callable[[], Any]) -> None:
        self._undo.append((what, action))

    def run(self) -> None:
        while self._undo:
            what, action = self._undo.pop()
            try:
                if action() is False:
                    log.warning("Cleanup: couldn't %s", what)
            except Exception as e:  # noqa: BLE001 - cleanup is best effort by design
                log.warning("Cleanup: couldn't %s: %s", what, e)


def delete_by_credentials(api: Api, username: str, passwords: Iterable[str]) -> bool:
    """Log in with the first password that works and delete the account (if it exists)."""
    for password in passwords:
        login = api.auth.try_login(username, password)
        if login.status_code == 200:
            r = api.client.send("DELETE", "/me", token=login.json()["access_token"])
            return r.status_code == 204
    return True  # never created, or already gone


def delete_playlist(playlist: PlaylistRef) -> bool:
    if playlist.owner.deleted:
        return True  # went with the account (cascade)
    status = playlist.owner.api.playlists.delete(playlist.id).status_code
    return status in (204, 404, 401)


# ------------------------------------------------------------------------------------------ run data


@dataclass
class RunData:
    """The run's shared fixtures (§4.2–4.5). Tests read them; they never change them."""

    api: Api
    run: str
    password: str
    catalog: Catalog | None = None
    owner: TestUser | None = None
    editor: TestUser | None = None
    viewer: TestUser | None = None
    stranger: TestUser | None = None
    pl_private: PlaylistRef | None = None
    pl_public: PlaylistRef | None = None
    pl_shared: PlaylistRef | None = None
    created_users: list[TestUser] = field(default_factory=list)
    #: sign-ups sent by tests through the endpoint under test: username → passwords to try
    signups: dict[str, set[str]] = field(default_factory=dict)
    _counter: int = 0

    @classmethod
    def create(cls, api: Api, run: str) -> RunData:
        """The setup of §4.5. On any failure, deletes whatever it already created."""
        data = cls(api=api, run=run, password=f"Test-pass-{run}")
        try:
            data._check_api_is_up()
            data.owner = data.sign_up("owner")
            data.editor = data.sign_up("editor")
            data.viewer = data.sign_up("viewer")
            data.stranger = data.sign_up("stranger")
            data.catalog = Catalog.resolve(api)
            data.pl_private = data._playlist(f"Hidden {run}")
            data.pl_public = data._playlist(f"Shown {run}")
            data.pl_shared = data._playlist(f"Shared {run}")
            owner = data.owner.api
            owner.follows.favorite(data.pl_public.id)
            owner.collaborators.put(data.pl_shared.id, data.editor.username, "editor")
            owner.collaborators.put(data.pl_shared.id, data.viewer.username, "viewer")
            data.editor.api.follows.follow_user(data.owner.username)
            data.stranger.api.follows.follow_user(data.owner.username)
        except BaseException:
            data.close()
            raise
        log.info("API test run %s against %s", run, api.client.base_url)
        return data

    def _check_api_is_up(self) -> None:
        try:
            r = self.api.client.send("GET", "/reference/playlist-roles")
        except Exception as e:
            raise ApiError(
                f"The dev API at {self.api.client.base_url} doesn't answer ({e}). Start it: make stack-up"
            ) from e
        if r.status_code != 200:
            raise ApiError(
                f"The dev API at {self.api.client.base_url} answered {r.status_code}. Start it: make stack-up"
            )

    def next_number(self) -> int:
        self._counter += 1
        return self._counter

    def sign_up(self, role: str) -> TestUser:
        """Sign up and log in ``t{run}.<role>``; the run deletes it at the end."""
        user = TestUser.sign_up(self.api, f"t{self.run}.{role}", self.password)
        self.created_users.append(user)
        return user

    def _playlist(self, name: str) -> PlaylistRef:
        created = self.owner.api.playlists.create(name, self.catalog.t123)
        return PlaylistRef(created["playlist_id"], name, self.owner, created["share_token"])

    @property
    def missing(self) -> str:
        """``{missing}``: a slug or username that doesn't exist."""
        return f"missing-{self.run}"

    def close(self) -> None:
        """Delete every user the run created; their playlists, follows and library go with them."""
        cleanup = Cleanup()
        for user in self.created_users:
            cleanup.defer(f"delete user {user}", user.delete)
        for username, passwords in self.signups.items():
            cleanup.defer(
                f"delete user {username}", lambda u=username, p=passwords: delete_by_credentials(self.api, u, p)
            )
        cleanup.run()
        log.info("API test run %s: deleted %d users", self.run, len(self.created_users) + len(self.signups))


# --------------------------------------------------------------------------------------------- fresh


class Fresh:
    """Function-scoped data (§4.2 ``fresh``, §4.3 ``pl_fresh``): created for one test, deleted
    right after it, newest first."""

    def __init__(self, data: RunData) -> None:
        self.data = data
        self.cleanup = Cleanup()

    def user(self, prefix: str = "f") -> TestUser:
        """A new user ``t{run}.f<n>``, signed up and logged in."""
        user = self.data.sign_up(f"{prefix}{self.data.next_number()}")
        self.cleanup.defer(f"delete user {user}", user.delete)
        return user

    def signup(self) -> Account:
        """A username nobody has yet (``t{run}.s<n>``) for a sign-up the test sends itself. The
        account is deleted after the test if it was created, also when the API should have refused it."""
        account = Account(f"t{self.data.run}.s{self.data.next_number()}", self.data.password)
        self.data.signups.setdefault(account.username, set()).add(account.password)
        self.cleanup.defer(
            f"delete user {account.username}",
            lambda: delete_by_credentials(self.data.api, account.username, [account.password, account.new_password]),
        )
        return account

    def playlist(self, owner: TestUser, tracks: Iterable[int] | None = None, name: str | None = None) -> PlaylistRef:
        """A private playlist of ``owner`` (default tracks ``{t1}``, ``{t2}``, ``{t3}``)."""
        tracks = self.data.catalog.t123 if tracks is None else list(tracks)
        name = name or f"Fresh {self.data.run} {self.data.next_number()}"
        created = owner.api.playlists.create(name, tracks)
        playlist = PlaylistRef(created["playlist_id"], name, owner, created["share_token"])
        self.cleanup.defer(f"delete playlist {name}", lambda: delete_playlist(playlist))
        return playlist

    def shared_playlist(self, tracks: Iterable[int] | None = None) -> PlaylistRef:
        """``pl_fresh`` of §9.5: ``owner``'s, with ``editor`` as editor and ``viewer`` as viewer."""
        playlist = self.playlist(self.data.owner, tracks)
        self.data.owner.api.collaborators.put(playlist.id, self.data.editor.username, "editor")
        self.data.owner.api.collaborators.put(playlist.id, self.data.viewer.username, "viewer")
        return playlist

    def user_with_playlists(self, count: int) -> TestUser:
        """A fresh user who already owns ``count`` (empty) playlists."""
        user = self.user()
        for i in range(count):
            user.api.playlists.create(f"Filler {self.data.run} {i + 1}")
        return user

    def sweep(self) -> None:
        """Delete what the fixture users own beyond the run's three playlists: for tests that create
        through the endpoint under test (create, copy), so a wrongly created playlist goes too."""
        keep = {self.data.pl_private.id, self.data.pl_public.id, self.data.pl_shared.id}
        for user in (self.data.owner, self.data.editor, self.data.viewer, self.data.stranger):
            r = user.api.client.send("GET", "/me/playlists", token=user.token, params={"role": "owner", "limit": 100})
            for item in r.json().get("items", []) if r.status_code == 200 else []:
                if item["playlist_id"] not in keep:
                    user.api.playlists.delete(item["playlist_id"])

    def at_favorite_limit(self) -> FavoritesAtLimit:
        """A fresh user with 5 favorites (5 own playlists, now public) and a 6th, private playlist."""
        user = self.user()
        favorites = [self.favorite(user, self.playlist(user, [], f"Fav {i + 1}")) for i in range(FAVORITE_LIMIT)]
        return FavoritesAtLimit(user, favorites, self.playlist(user, [], "Spare"))

    def favorited_in_order(self, *names: str) -> TestUser:
        """A fresh user who owns playlists named ``names`` and favorited them in that order."""
        user = self.user()
        for name in names:
            self.favorite(user, self.playlist(user, [], name))
        return user

    def favorite(self, user: TestUser, playlist: PlaylistRef) -> PlaylistRef:
        """``user`` favorites ``playlist`` (which makes it public)."""
        user.api.follows.favorite(playlist.id)
        return playlist

    def close(self) -> None:
        self.cleanup.run()


@dataclass
class CatalogRow:
    """A catalog row the admin tests created (``{admin_artist}`` is its ID). The API can't delete
    catalog rows: they stay until ``make stack-reset``; their names contain the run ID."""

    id: int
    name: str
    slug: str | None = None

    def __str__(self) -> str:
        return str(self.id)


@dataclass
class FavoritesAtLimit:
    """``{full.user.token}``, ``{full.favorites[0]}``, ``{full.spare}``."""

    user: TestUser
    favorites: list[PlaylistRef]
    spare: PlaylistRef


@dataclass
class Account:
    """Credentials for a sign-up a test sends itself (T-ACC-01)."""

    username: str
    password: str

    @property
    def email(self) -> str:
        return f"{self.username}@example.com"

    @property
    def new_password(self) -> str:
        return f"New-{self.password}"

    def __str__(self) -> str:
        return self.username


class Text:
    """Strings of a given length for limit cases: ``{text.x121}`` is 121 × ``x``, ``{text.e37}``
    is 37 × ``é`` (74 bytes in UTF-8), ``{text.space3}`` three spaces."""

    _chars: ClassVar[dict[str, str]] = {"x": "x", "e": "é", "a": "a", "space": " "}

    def __getattr__(self, name: str) -> str:
        if name.startswith("ids") and name[3:].isdigit():
            return ",".join(str(i) for i in range(1, int(name[3:]) + 1))  # {text.ids101}: "1,2,…,101"
        for prefix, char in self._chars.items():
            if name.startswith(prefix) and name[len(prefix) :].isdigit():
                return char * int(name[len(prefix) :])
        raise AttributeError(name)
