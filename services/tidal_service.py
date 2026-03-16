"""Tidal API v2 service — search, match, create playlists, add tracks."""

import time
import requests
import config

COUNTRY_CODE = "US"


class TidalService:
    def __init__(self, access_token: str):
        self.token = access_token
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/vnd.api+json",
            "Accept": "application/vnd.api+json",
        }
        self._user_id: str | None = None

    def _get(self, url: str, params: dict | None = None) -> dict:
        """GET with rate-limit retry."""
        for attempt in range(5):
            resp = requests.get(url, headers=self.headers, params=params)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok:
                print(f"  [Tidal] GET {url} → {resp.status_code}: {resp.text[:500]}")
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError("Tidal rate limit exceeded after retries.")

    def _post(self, url: str, json_data: dict) -> dict:
        """POST with rate-limit retry."""
        for attempt in range(5):
            resp = requests.post(url, headers=self.headers, json=json_data)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok:
                print(f"  [Tidal] POST {url} → {resp.status_code}: {resp.text[:500]}")
            resp.raise_for_status()
            return resp.json() if resp.content else {}
        raise RuntimeError("Tidal rate limit exceeded after retries.")

    def get_user_id(self) -> str:
        """Get the authenticated user's ID."""
        if self._user_id:
            return self._user_id
        data = self._get(f"{config.TIDAL_API_BASE}/users/me")
        self._user_id = data["data"]["id"]
        return self._user_id

    # ── Track Matching ──────────────────────────────────────────────

    @staticmethod
    def _parse_quality(attributes: dict) -> str:
        """Derive a quality label from Tidal mediaTags."""
        tags = attributes.get("mediaTags", []) or []
        if "HIRES_LOSSLESS" in tags:
            return "MAX"
        if "LOSSLESS" in tags:
            return "HIGH"
        return "STANDARD"

    def lookup_tracks_by_isrc(self, isrcs: list[str]) -> dict[str, dict]:
        """
        Batch lookup tracks by ISRC (max 20 per request).
        Returns {isrc: {"id": tidal_track_id, "quality": "MAX"|"HIGH"|"STANDARD"}}.
        """
        results = {}
        for i in range(0, len(isrcs), 20):
            chunk = isrcs[i : i + 20]
            params = {
                "filter[isrc]": ",".join(chunk),
                "countryCode": COUNTRY_CODE,
                "include": "artists",
            }
            data = self._get(f"{config.TIDAL_API_BASE}/tracks", params=params)
            for track in data.get("data", []):
                attrs = track.get("attributes", {})
                isrc = attrs.get("isrc")
                if isrc:
                    results[isrc.upper()] = {
                        "id": track["id"],
                        "quality": self._parse_quality(attrs),
                    }
            # Be polite with rate limits
            if i + 20 < len(isrcs):
                time.sleep(0.2)
        return results

    def search_track(self, name: str, artist: str) -> dict | None:
        """
        Fallback: search Tidal catalog by track name + artist.
        Returns {"id": tidal_track_id, "quality": ...} or None.
        """
        query = f"{name} {artist}"
        params = {
            "countryCode": COUNTRY_CODE,
            "include": "tracks",
        }
        try:
            data = self._get(
                f"{config.TIDAL_API_BASE}/searchResults/{query}", params=params
            )
            included = data.get("included", [])
            for item in included:
                if item.get("type") == "tracks":
                    attrs = item.get("attributes", {})
                    return {
                        "id": item["id"],
                        "quality": self._parse_quality(attrs),
                    }
        except requests.HTTPError:
            pass
        return None

    # ── Playlist Management ─────────────────────────────────────────

    def _delete(self, url: str) -> None:
        """DELETE with rate-limit retry."""
        for attempt in range(5):
            resp = requests.delete(url, headers=self.headers)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok:
                print(f"  [Tidal] DELETE {url} → {resp.status_code}: {resp.text[:500]}")
            resp.raise_for_status()
            return
        raise RuntimeError("Tidal rate limit exceeded after retries.")

    def get_my_playlists(self, user_id: str | None = None, country_code: str = "US") -> list[dict]:
        """Get all playlists owned by the current user.
        Uses api.tidal.com/v2/playlists/me (requires r_usr scope)."""
        playlists: list[dict] = []
        url = "https://api.tidal.com/v2/playlists/me"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.api+json",
            "Content-Type": "application/vnd.api+json",
        }
        params = {"limit": 100, "countryCode": country_code}
        print(f"  [Tidal] Listing playlists: GET {url}")

        while url:
            resp = requests.get(url, headers=headers, params=params)
            print(f"  [Tidal] → {resp.status_code}")
            if not resp.ok:
                print(f"  [Tidal] Error: {resp.text[:500]}")
                break
            data = resp.json()
            # Handle JSON:API format
            for p in data.get("data", []):
                attrs = p.get("attributes", {})
                playlists.append({
                    "id": p["id"],
                    "name": attrs.get("name", ""),
                    "tracks": attrs.get("numberOfItems", 0),
                })
            # Handle v1-style format
            for p in data.get("items", []):
                playlists.append({
                    "id": p.get("uuid", p.get("id", "")),
                    "name": p.get("title", p.get("name", "")),
                    "tracks": p.get("numberOfTracks", p.get("numberOfItems", 0)),
                })
            # Pagination
            next_link = data.get("links", {}).get("next")
            url = next_link if next_link else None
            params = None  # next link includes params

        print(f"  [Tidal] Found {len(playlists)} playlists")
        return playlists

    def delete_playlist(self, playlist_id: str) -> None:
        """Delete a playlist by ID."""
        self._delete(f"{config.TIDAL_API_BASE}/playlists/{playlist_id}")

    def create_playlist(self, name: str, description: str = "") -> str:
        """Create a new playlist. Returns the playlist ID (UUID)."""
        payload = {
            "data": {
                "type": "playlists",
                "attributes": {
                    "name": name,
                    "description": description,
                },
            }
        }
        data = self._post(f"{config.TIDAL_API_BASE}/playlists", payload)
        playlist_id = data["data"]["id"]
        print(f"  [Tidal] Created playlist: {name} ({playlist_id})")
        return playlist_id

    def add_tracks_to_playlist(self, playlist_id: str, track_ids: list[str]) -> None:
        """Add tracks to a playlist (batched, max 20 per request)."""
        for i in range(0, len(track_ids), 20):
            chunk = track_ids[i : i + 20]
            payload = {
                "data": [
                    {"type": "tracks", "id": tid} for tid in chunk
                ]
            }
            url = f"{config.TIDAL_API_BASE}/playlists/{playlist_id}/relationships/items"
            self._post(url, payload)
            if i + 20 < len(track_ids):
                time.sleep(0.3)
