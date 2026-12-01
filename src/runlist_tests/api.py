"""The endpoints the fixtures need, grouped by area and bound to a caller.

``Api(client).as_(user).playlists.create(...)``. These methods exist for *setup and cleanup*: they
expect success and raise :class:`ApiError` otherwise. The cases under test are the YAML files; they
send their own requests through Tavern.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol

import requests

from .http import ApiClient, expect


class Caller(Protocol):
    @property
    def token(self) -> str | None: ...


class _Area:
    def __init__(self, api: Api) -> None:
        self._api = api

    def _send(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        return self._api.client.send(method, path, token=self._api.token(), **kwargs)


class AuthClient(_Area):
    def login(self, username: str, password: str) -> dict[str, Any]:
        """``POST /auth/login`` → the token pair."""
        r = self._api.client.send("POST", "/auth/login", json={"username": username, "password": password})
        return expect(r, 200).json()

    def try_login(self, username: str, password: str) -> requests.Response:
        return self._api.client.send("POST", "/auth/login", json={"username": username, "password": password})


class AccountClient(_Area):
    def sign_up(self, username: str, password: str, **fields: Any) -> dict[str, Any]:
        body = {
            "username": username,
            "display_name": fields.pop("display_name", username),
            "email": fields.pop("email", f"{username}@example.com"),
            "password": password,
            **fields,
        }
        return expect(self._api.client.send("POST", "/users", json=body), 201).json()

    def me(self) -> dict[str, Any]:
        return expect(self._send("GET", "/me"), 200).json()

    def delete(self) -> requests.Response:
        """``DELETE /me``: cascades to the user's playlists, collaborations, library and follows."""
        return self._send("DELETE", "/me")


class PlaylistsClient(_Area):
    def create(self, name: str, track_ids: Iterable[int] = ()) -> dict[str, Any]:
        r = expect(self._send("POST", "/playlists", json={"name": name, "track_ids": list(track_ids)}), 201)
        return {**r.json(), "_etag": r.headers.get("ETag")}

    def get(self, playlist_id: int) -> requests.Response:
        return self._send("GET", f"/playlists/{playlist_id}")

    def etag(self, playlist_id: int) -> str:
        """The playlist's current version, as the ETag to send back in ``If-Match`` (opaque, §3 rule 6)."""
        return expect(self.get(playlist_id), 200).headers["ETag"]

    def delete(self, playlist_id: int) -> requests.Response:
        return self._send("DELETE", f"/playlists/{playlist_id}")

    def add_tracks(self, playlist_id: int, track_ids: Iterable[int]) -> dict[str, Any]:
        etag = self.etag(playlist_id)
        r = self._send(
            "POST", f"/playlists/{playlist_id}/tracks", json={"track_ids": list(track_ids)}, headers={"If-Match": etag}
        )
        return expect(r, 201).json()


class CollaboratorsClient(_Area):
    def put(self, playlist_id: int, username: str, role: str) -> dict[str, Any]:
        r = self._send("PUT", f"/playlists/{playlist_id}/collaborators/{username}", json={"role": role})
        return expect(r, 200, 201).json()


class FollowsClient(_Area):
    def favorite(self, playlist_id: int, replaces: int | None = None) -> dict[str, Any]:
        body = {"replaces": replaces} if replaces else None
        kwargs = {"json": body} if body else {}
        return expect(self._send("PUT", f"/me/following/playlists/{playlist_id}", **kwargs), 200).json()

    def unfavorite(self, playlist_id: int) -> dict[str, Any]:
        return expect(self._send("DELETE", f"/me/following/playlists/{playlist_id}"), 200).json()

    def follow_user(self, username: str) -> None:
        expect(self._send("PUT", f"/me/following/users/{username}"), 204)

    def follow_artist(self, slug: str) -> None:
        expect(self._send("PUT", f"/me/following/artists/{slug}"), 204)


class LibraryClient(_Area):
    def like(self, track_id: int) -> None:
        expect(self._send("PUT", f"/me/tracks/{track_id}"), 204)

    def save_album(self, album_id: int) -> None:
        expect(self._send("PUT", f"/me/albums/{album_id}"), 204)


class CatalogClient(_Area):
    def get(self, path: str, **params: Any) -> Any:
        return expect(self._send("GET", path, params=params or None), 200).json()


class Api:
    def __init__(self, client: ApiClient, caller: Caller | None = None) -> None:
        self.client = client
        self.caller = caller

    def as_(self, caller: Caller | None) -> Api:
        return Api(self.client, caller)

    def token(self) -> str | None:
        return self.caller.token if self.caller is not None else None

    @property
    def auth(self) -> AuthClient:
        return AuthClient(self)

    @property
    def account(self) -> AccountClient:
        return AccountClient(self)

    @property
    def playlists(self) -> PlaylistsClient:
        return PlaylistsClient(self)

    @property
    def collaborators(self) -> CollaboratorsClient:
        return CollaboratorsClient(self)

    @property
    def follows(self) -> FollowsClient:
        return FollowsClient(self)

    @property
    def library(self) -> LibraryClient:
        return LibraryClient(self)

    @property
    def catalog(self) -> CatalogClient:
        return CatalogClient(self)
