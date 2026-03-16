"""Spotify API service — reads playlists and track metadata."""

import time
import requests
import config


class SpotifyService:
    def __init__(self, access_token: str):
        self.token = access_token
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def _get(self, url: str, params: dict | None = None) -> dict:
        """Make a GET request with automatic rate-limit retry."""
        for attempt in range(5):
            resp = requests.get(url, headers=self.headers, params=params)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Spotify] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError("Spotify rate limit exceeded after retries.")

    def get_current_user(self) -> dict:
        """Get the authenticated user's profile."""
        return self._get(f"{config.SPOTIFY_API_BASE}/me")

    def get_playlists(self) -> list[dict]:
        """Get all playlists for the current user (handles pagination)."""
        playlists = []
        url = f"{config.SPOTIFY_API_BASE}/me/playlists"
        params = {"limit": 50}

        while url:
            data = self._get(url, params=params)
            playlists.extend(data.get("items", []))
            url = data.get("next")
            params = None  # next URL includes params
        return playlists

    def get_liked_tracks(self) -> list[dict]:
        """Get all Liked Songs (saved tracks) for the current user."""
        tracks = []
        url = f"{config.SPOTIFY_API_BASE}/me/tracks"
        params = {"limit": 50}

        while url:
            data = self._get(url, params=params)
            for item in data.get("items", []):
                track = item.get("track")
                if not track or not track.get("id"):
                    continue
                external_ids = track.get("external_ids", {})
                tracks.append({
                    "name": track.get("name", ""),
                    "artists": [a["name"] for a in track.get("artists", [])],
                    "album": track.get("album", {}).get("name", ""),
                    "isrc": external_ids.get("isrc"),
                    "spotify_uri": track.get("uri"),
                    "duration_ms": track.get("duration_ms"),
                })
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
        """
        tracks = []
        url = f"{config.SPOTIFY_API_BASE}/playlists/{playlist_id}/items"
        params = {"limit": 100, "fields": "items(track(name,artists(name),album(name),external_ids,uri,duration_ms,id)),next"}

        while url:
            data = self._get(url, params=params)
            for item in data.get("items", []):
                track = item.get("track")
                if not track or not track.get("id"):
                    continue  # skip local files or null entries

                external_ids = track.get("external_ids", {})
                tracks.append({
                    "name": track.get("name", ""),
                    "artists": [a["name"] for a in track.get("artists", [])],
                    "album": track.get("album", {}).get("name", ""),
                    "isrc": external_ids.get("isrc"),
                    "spotify_uri": track.get("uri"),
                    "duration_ms": track.get("duration_ms"),
                })
            url = data.get("next")
            params = None
        return tracks
