"""The endpoint inventory of API-Test-Design.md §8 and the paged lists, as data for the
data-driven cross-cutting tests (X-01, X-02, X-08).

Paths are templates over the run's data: ``{owner}``, ``{pl_public}``, ``{catalog.genre_id}``.
Bad-token cases never reach a handler, so the IDs in the protected paths only need the right shape.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Auth(Enum):
    PUBLIC = "–"
    MIXED = "– / ✓"  # public for public playlists, a token for the rest
    TOKEN = "✓"  # any token, or a role on the playlist / the account


@dataclass(frozen=True)
class Endpoint:
    id: str
    method: str
    path: str
    auth: Auth

    def __str__(self) -> str:
        return f"{self.id} {self.method} {self.path}"


E = Endpoint
P, M, T = Auth.PUBLIC, Auth.MIXED, Auth.TOKEN
NIL_UUID = "00000000-0000-0000-0000-000000000000"

ENDPOINTS: tuple[Endpoint, ...] = (
    E("T-AUTH-01", "POST", "/auth/login", P),
    E("T-AUTH-02", "POST", "/auth/refresh", P),
    E("T-AUTH-03", "POST", "/auth/logout", P),
    E("T-ACC-01", "POST", "/users", P),
    E("T-ACC-02", "GET", "/me", T),
    E("T-ACC-03", "PATCH", "/me", T),
    E("T-ACC-04", "DELETE", "/me", T),
    E("T-ACC-05", "PUT", "/me/password", T),
    E("T-ACC-06", "GET", "/me/playlists", T),
    E("T-ACC-07", "GET", "/me/feed", T),
    E("T-USR-01", "GET", "/users/oscargm", P),
    E("T-USR-02", "GET", "/users/oscargm/playlists", P),
    E("T-USR-03", "GET", "/users/oscargm/favorites", P),
    E("T-USR-04", "GET", "/users/oscargm/followers", P),
    E("T-USR-05", "GET", "/users/oscargm/following", P),
    E("T-PL-01", "POST", "/playlists", T),
    E("T-PL-02", "GET", "/playlists/1", M),
    E("T-PL-03", "PATCH", "/playlists/1", T),
    E("T-PL-04", "DELETE", "/playlists/1", T),
    E("T-PL-05", "GET", "/playlists/random", M),
    E("T-PL-06", "GET", f"/playlists/shared/{NIL_UUID}", P),
    E("T-PL-07", "POST", "/playlists/1/share-token", T),
    E("T-PL-08", "POST", "/playlists/1/copy", T),
    E("T-PLT-01", "GET", "/playlists/1/tracks", M),
    E("T-PLT-02", "GET", f"/playlists/shared/{NIL_UUID}/tracks", P),
    E("T-PLT-03", "POST", "/playlists/1/tracks", T),
    E("T-PLT-04", "POST", "/playlists/1/tracks/move", T),
    E("T-PLT-05", "DELETE", "/playlists/1/tracks/1", T),
    E("T-PLT-06", "DELETE", "/playlists/1/tracks?track_id=1", T),
    E("T-COL-01", "GET", "/playlists/1/collaborators", T),
    E("T-COL-02", "PUT", "/playlists/1/collaborators/oscargm", T),
    E("T-COL-03", "DELETE", "/playlists/1/collaborators/oscargm", T),
    E("T-LIB-01", "GET", "/me/tracks", T),
    E("T-LIB-02", "PUT", "/me/tracks/1", T),
    E("T-LIB-03", "DELETE", "/me/tracks/1", T),
    E("T-LIB-04", "GET", "/me/tracks/contains?ids=1", T),
    E("T-LIB-05", "GET", "/me/albums", T),
    E("T-LIB-06", "PUT", "/me/albums/1", T),
    E("T-LIB-07", "DELETE", "/me/albums/1", T),
    E("T-FOL-01", "PUT", "/me/following/playlists/1", T),
    E("T-FOL-02", "DELETE", "/me/following/playlists/1", T),
    E("T-FOL-03", "PUT", "/me/following/artists/the-beatles", T),
    E("T-FOL-04", "DELETE", "/me/following/artists/the-beatles", T),
    E("T-FOL-05", "PUT", "/me/following/users/oscargm", T),
    E("T-FOL-06", "DELETE", "/me/following/users/oscargm", T),
    E("T-FOL-07", "GET", "/me/following/artists", T),
    E("T-FOL-08", "GET", "/me/following/playlists", T),
    E("T-FOL-09", "GET", "/playlists/1/followers", M),
    E("T-CAT-01", "GET", "/artists", P),
    E("T-CAT-02", "GET", "/artists/the-beatles", P),
    E("T-CAT-03", "GET", "/artists/the-beatles/albums", P),
    E("T-CAT-04", "GET", "/artists/the-beatles/members", P),
    E("T-CAT-05", "GET", "/artists/the-beatles/albums/abbey-road", P),
    E("T-CAT-06", "GET", "/albums/1", P),
    E("T-CAT-07", "GET", "/albums/1/tracks", P),
    E("T-CAT-08", "GET", "/tracks?q=daft", P),
    E("T-CAT-09", "GET", "/tracks/random", P),
    E("T-CAT-10", "GET", "/tracks/1", P),
    E("T-CAT-11", "GET", "/songs/1", P),
    E("T-CAT-12", "GET", "/songs/1/recordings", P),
    E("T-CAT-13", "GET", "/people/1", P),
    E("T-CAT-14", "GET", "/genres", P),
    E("T-CAT-15", "GET", "/genres/1/albums", P),
    E("T-CAT-16", "GET", "/labels/apple", P),
    E("T-SRC-01", "GET", "/search?q=beatles", P),
    E("T-REF-01", "GET", "/reference/countries", P),
    E("T-ADM-01", "POST", "/admin/artists", T),
    E("T-ADM-02", "PATCH", "/admin/artists/1", T),
    E("T-ADM-03", "POST", "/admin/albums", T),
    E("T-ADM-04", "POST", "/admin/albums/1/tracks", T),
    E("T-ADM-05", "PUT", "/admin/albums/1/genres", T),
    E("T-ADM-06", "POST", "/admin/songs/1/credits", T),
    E("T-ADMU-01", "PUT", "/admin/users/oscargm/role", T),
    E("T-ADMU-02", "PUT", "/admin/users/oscargm/password", T),
)

PROTECTED = tuple(e for e in ENDPOINTS if e.auth is not Auth.PUBLIC)
PUBLIC = tuple(e for e in ENDPOINTS if e.auth is Auth.PUBLIC)


@dataclass(frozen=True)
class PagedList:
    """A paged list (§6): ``limit``/``offset`` with defaults 20 and 0. ``caller`` is ``None``
    (anon) or the name of the run's fixture user who reads it."""

    name: str
    path: str
    caller: str | None = None

    def __str__(self) -> str:
        return self.name


PAGED_LISTS: tuple[PagedList, ...] = (
    PagedList("GET /artists", "/artists"),
    PagedList("GET /artists/{slug}/albums", "/artists/{catalog.band}/albums"),
    PagedList("GET /genres/{id}/albums", "/genres/{catalog.genre_id}/albums"),
    PagedList("GET /tracks?q=", "/tracks?q=daft"),
    PagedList("GET /users/{u}/playlists", "/users/{owner}/playlists"),
    PagedList("GET /users/{u}/followers", "/users/{owner}/followers"),
    PagedList("GET /users/{u}/following", "/users/{stranger}/following"),
    PagedList("GET /playlists/{id}/tracks", "/playlists/{pl_public}/tracks"),
    PagedList("GET /playlists/{id}/followers", "/playlists/{pl_public}/followers"),
    PagedList("GET /me/playlists", "/me/playlists", "stranger"),
    PagedList("GET /me/feed", "/me/feed", "stranger"),
    PagedList("GET /me/tracks", "/me/tracks", "stranger"),
    PagedList("GET /me/albums", "/me/albums", "stranger"),
    PagedList("GET /me/following/artists", "/me/following/artists", "stranger"),
    PagedList("GET /me/following/playlists", "/me/following/playlists", "stranger"),
)

assert len(ENDPOINTS) == 74, "API-Test-Design.md §8 lists 74 endpoints"
