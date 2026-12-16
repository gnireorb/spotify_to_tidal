"""Spotify API service — reads playlists and track metadata."""

import time
import requests
import config

PLAYLIST_ITEMS_PAGE_LIMIT = 50
LIBRARY_PAGE_LIMIT = 50
PLAYLISTS_PAGE_LIMIT = 50
SEARCH_MAX_LIMIT = 10

_TRACK_SUBFIELDS = "name,artists(name),album(name),external_ids,uri,duration_ms,id"
_PLAYLIST_ITEM_FIELDS = (
    f"items(is_local,item({_TRACK_SUBFIELDS}),track({_TRACK_SUBFIELDS}))"
)


class SpotifyAPIError(RuntimeError):
    """Generic Spotify Web API failure."""


class SpotifyQuotaExceeded(SpotifyAPIError):
    """The developer account quota has been exhausted (429 QUOTA_EXCEEDED)."""


class PlaylistNotAccessible(SpotifyAPIError):
    """Playlist contents are not readable by the authenticated user."""


def playlist_track_total(playlist: dict) -> int:
    """Number of tracks in a playlist object, 0 when contents are withheld."""
    container = playlist.get("items") or playlist.get("tracks") or {}
    if isinstance(container, dict):
        return container.get("total") or 0
    return 0


def playlist_is_readable(playlist: dict, user_id: str | None) -> bool:
    """Whether the playlist's contents can still be fetched."""
    if playlist.get("collaborative"):
        return True
    owner_id = (playlist.get("owner") or {}).get("id")
    if user_id and owner_id:
        return owner_id == user_id
    return bool(playlist.get("items") or playlist.get("tracks"))


def _extract_item(entry: dict) -> dict | None:
    """Read the track object from a playlist entry (`item`, or legacy `track`)."""
    if not isinstance(entry, dict):
        return None
    return entry.get("item") or entry.get("track")


def _normalize_track(track: dict | None) -> dict | None:
    """
    Flatten a Spotify track object into the shape the transfer logic expects.

    Returns None for local files, podcast episodes and null entries.
    """
    if not track or not track.get("id"):
        return None
    if track.get("type") not in (None, "track"):
        return None

    external_ids = track.get("external_ids") or {}
    return {
        "name": track.get("name", ""),
        "artists": [a.get("name", "") for a in (track.get("artists") or [])],
        "album": (track.get("album") or {}).get("name", ""),
        "isrc": external_ids.get("isrc"),
        "spotify_uri": track.get("uri"),
        "duration_ms": track.get("duration_ms"),
    }


class SpotifyService:
    def __init__(self, access_token: str, market: str | None = None):
        self.token = access_token
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.market = market

    def _get(self, url: str, params: dict | None = None) -> dict:
        """Make a GET request with automatic rate-limit retry."""
        for _ in range(5):
            resp = requests.get(url, headers=self.headers, params=params)

            if resp.status_code == 429:
                if self._is_quota_exceeded(resp):
                    raise SpotifyQuotaExceeded(
                        "Spotify developer quota exceeded. Quotas are counted per "
                        "developer account and reset on Spotify's schedule."
                    )
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Spotify] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue

            if resp.status_code == 403 and "/items" in url:
                raise PlaylistNotAccessible(
                    "Spotify no longer exposes the contents of playlists you don't "
                    "own or collaborate on (February 2026 change)."
                )

            resp.raise_for_status()
            return resp.json()

        raise SpotifyAPIError("Spotify rate limit exceeded after retries.")

    @staticmethod
    def _is_quota_exceeded(resp: requests.Response) -> bool:
        try:
            return (resp.json().get("error") or {}).get("reason") == "QUOTA_EXCEEDED"
        except ValueError:
            return False

    def get_current_user(self) -> dict:
        """Get the authenticated user's profile."""
        return self._get(f"{config.SPOTIFY_API_BASE}/me")

    def get_playlists(self) -> list[dict]:
        """Get all playlists for the current user (handles pagination)."""
        playlists = []
        url = f"{config.SPOTIFY_API_BASE}/me/playlists"
        params = {"limit": PLAYLISTS_PAGE_LIMIT}

        while url:
            data = self._get(url, params=params)
            playlists.extend(data.get("items", []))
            url = data.get("next")
            params = None
        return playlists

    def get_liked_tracks(self) -> list[dict]:
        """Get all Liked Songs (saved tracks) for the current user."""
        tracks = []
        url = f"{config.SPOTIFY_API_BASE}/me/tracks"
        params = {"limit": LIBRARY_PAGE_LIMIT}
        if self.market:
            params["market"] = self.market

        while url:
            data = self._get(url, params=params)
            for entry in data.get("items", []):
                normalized = _normalize_track(_extract_item(entry))
                if normalized:
                    tracks.append(normalized)
            url = data.get("next")
            params = None
        return tracks

    def get_liked_count(self) -> int:
        """Get the total number of Liked Songs."""
        data = self._get(f"{config.SPOTIFY_API_BASE}/me/tracks", params={"limit": 1})
        return data.get("total", 0)

    def get_playlist_tracks(self, playlist_id: str) -> list[dict]:
        """
        Get all tracks in a playlist, returning a list of dicts with:
        - name, artists, album, isrc, spotify_uri, duration_ms

        Raises PlaylistNotAccessible when the user neither owns the playlist
        nor collaborates on it.
        """
        url = f"{config.SPOTIFY_API_BASE}/playlists/{playlist_id}/items"
        tracks: list[dict] = []
        offset = 0
        use_fields = True

        while True:
            params = {"limit": PLAYLIST_ITEMS_PAGE_LIMIT, "offset": offset}
            if self.market:
                params["market"] = self.market
            if use_fields:
                params["fields"] = _PLAYLIST_ITEM_FIELDS

            data = self._get(url, params=params)
            entries = data.get("items") or []
            if not entries:
                break

            page = [t for t in (_normalize_track(_extract_item(e)) for e in entries) if t]

            if not page and use_fields:
                use_fields = False
                continue

            tracks.extend(page)
            if len(entries) < PLAYLIST_ITEMS_PAGE_LIMIT:
                break
            offset += len(entries)

        return tracks
