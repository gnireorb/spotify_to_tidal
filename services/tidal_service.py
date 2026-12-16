"""Tidal API v2 service — search, match, create playlists, add tracks."""

import base64
import binascii
import json
import time
from urllib.parse import urljoin, urlsplit

import requests
import config

COUNTRY_CODE = "US"

PLAYLIST_ITEMS_PAGE_LIMIT = 100

# Tidal refuses to grow a playlist past 10,000 items.
PLAYLIST_MAX_ITEMS = 10000

# Attempts per 20-track batch before splitting it to find bad track ids.
ADD_RETRIES = 3

# Statuses that mean "stop", not "one of these tracks is bad".
_FATAL_ADD_STATUSES = {401, 403}


class PlaylistListingFailed(RuntimeError):
    """Could not enumerate the user's Tidal playlists."""


class TrackAddFailed(RuntimeError):
    """Tidal rejected a batch of tracks. `added` counts the ones that made it."""

    def __init__(self, message: str, added: int = 0, status: int = 0):
        super().__init__(message)
        self.added = added
        self.status = status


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

    def _post(self, url: str, json_data: dict, log_errors: bool = True) -> dict:
        """POST with rate-limit retry."""
        for attempt in range(5):
            resp = requests.post(url, headers=self.headers, json=json_data)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok and log_errors:
                print(f"  [Tidal] POST {url} → {resp.status_code}: {resp.text[:500]}")
            resp.raise_for_status()
            return resp.json() if resp.content else {}
        raise RuntimeError("Tidal rate limit exceeded after retries.")

    def _patch(self, url: str, json_data: dict) -> None:
        """PATCH with rate-limit retry."""
        for attempt in range(5):
            resp = requests.patch(url, headers=self.headers, json=json_data)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            if not resp.ok:
                print(f"  [Tidal] PATCH {url} → {resp.status_code}: {resp.text[:500]}")
            resp.raise_for_status()
            return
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

    # ── Listing the user's own playlists ────────────────────────────

    def _probe(self, url: str, params: dict | None) -> tuple[bool, int, dict]:
        """GET without raising — returns (ok, status_code, json). Used to try
        several endpoints in turn without spamming errors."""
        for _ in range(5):
            resp = requests.get(url, headers=self.headers, params=params)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 2))
                print(f"  [Tidal] Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            try:
                body = resp.json() if resp.content else {}
            except ValueError:
                body = {}
            return resp.ok, resp.status_code, body
        return False, 429, {}

    def _user_id_from_token(self) -> str | None:
        """Read the `uid` claim straight out of the Tidal access token.

        Tidal issues JWTs whose payload carries the numeric user id, so this
        works even when the token wasn't granted the `user.read` scope needed
        by /users/me. The signature is not verified — we only use the claim to
        build a URL, and the server still authorizes the request.
        """
        try:
            payload = self.token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
        except (IndexError, ValueError, TypeError, binascii.Error):
            return None  # opaque (non-JWT) token — fall back to /users/me
        uid = claims.get("uid") or claims.get("sub") or claims.get("userId")
        return str(uid) if uid else None

    def _try_user_id(self) -> str | None:
        """Best-effort user id: JWT claim first, then /users/me."""
        uid = self._user_id_from_token()
        if uid:
            self._user_id = uid
            return uid
        try:
            return self.get_user_id()
        except Exception as exc:
            print(f"  [Tidal] Could not resolve user id ({exc.__class__.__name__}) — "
                  "token may lack the user.read scope.")
            return None

    @staticmethod
    def _playlist_entry(item: dict, included: dict[str, dict]) -> dict | None:
        """Normalize one JSON:API playlist entry (from `data` or a relationship)."""
        if item.get("type") != "playlists" or item.get("id") is None:
            return None
        pid = str(item["id"])
        attrs = item.get("attributes") or included.get(pid, {})
        return {
            "id": pid,
            "name": attrs.get("name", "") or attrs.get("title", ""),
            "tracks": attrs.get("numberOfItems", 0) or 0,
            # None = this endpoint returned no attributes at all, so the
            # description is unknown and must be fetched on demand. When
            # attributes ARE present, an absent/null description means the
            # playlist genuinely has none — no extra request needed.
            "description": (attrs.get("description") or "") if attrs else None,
        }

    def _collect(self, url: str, params: dict | None) -> tuple[bool, list[dict]]:
        """Walk a paginated JSON:API playlist listing. Returns (ok, playlists)."""
        playlists: list[dict] = []
        while url:
            ok, status, data = self._probe(url, params)
            if not ok:
                err = (data.get("errors") or [{}])[0]
                detail = err.get("detail") or data.get("description") or ""
                print(f"  [Tidal] → {status} {detail}".rstrip())
                return False, playlists

            included = {
                str(i["id"]): i.get("attributes", {})
                for i in data.get("included", [])
                if i.get("type") == "playlists" and i.get("id") is not None
            }
            for item in data.get("data", []):
                entry = self._playlist_entry(item, included)
                if entry:
                    playlists.append(entry)

            next_link = (data.get("links") or {}).get("next")
            url = self._absolute(next_link) if next_link else None
            params = None  # the next link already carries its params
        return True, playlists

    def _hydrate_names(self, playlists: list[dict], country_code: str) -> None:
        """Fill in names for entries that came back as bare relationship refs."""
        missing = [p for p in playlists if not p["name"]]
        if not missing:
            return
        by_id = {p["id"]: p for p in missing}
        ids = list(by_id)
        for i in range(0, len(ids), 20):
            chunk = ids[i : i + 20]
            ok, _, data = self._probe(
                f"{config.TIDAL_API_BASE}/playlists",
                {"filter[id]": ",".join(chunk), "countryCode": country_code},
            )
            if not ok:
                return
            for item in data.get("data", []):
                target = by_id.get(str(item.get("id")))
                if target:
                    attrs = item.get("attributes", {})
                    target["name"] = attrs.get("name", "") or attrs.get("title", "")
                    target["tracks"] = attrs.get("numberOfItems", 0) or target["tracks"]
                    target["description"] = attrs.get("description", "")

    def get_my_playlists(
        self,
        user_id: str | None = None,
        country_code: str = "US",
        raise_on_error: bool = False,
    ) -> list[dict]:
        """Get all playlists owned by the current user.

        Uses the public API at openapi.tidal.com/v2. The legacy
        api.tidal.com host is NOT used: it requires the first-party `r_usr`
        scope, which apps registered on the Developer Dashboard cannot obtain.

        By default a failed request returns whatever was collected. Pass
        raise_on_error=True when an empty result would be misread as "user has
        no playlists" (e.g. sync mode, where that would create duplicates).
        """
        uid = user_id or self._user_id or self._try_user_id()

        candidates: list[tuple[str, dict]] = []
        if uid:
            # The documented endpoint (JSON:API spec, collection.read scope).
            candidates.append((
                f"{config.TIDAL_API_BASE}/userCollections/{uid}/relationships/playlists",
                {"countryCode": country_code, "include": "playlists"},
            ))
            candidates.append((
                f"{config.TIDAL_API_BASE}/playlists",
                {"countryCode": country_code, "filter[r.owners.id]": uid},
            ))
        # Kept last: 404s today, but harmless if Tidal ships it later.
        candidates.append(
            (f"{config.TIDAL_API_BASE}/playlists/me", {"countryCode": country_code}))

        any_ok = False
        for url, params in candidates:
            print(f"  [Tidal] Listing playlists: GET {url}")
            ok, playlists = self._collect(url, params)
            if not ok:
                continue
            any_ok = True
            if playlists:
                self._hydrate_names(playlists, country_code)
                print(f"  [Tidal] Found {len(playlists)} playlists")
                return playlists

        if not any_ok:
            message = (
                "Could not list your Tidal playlists — every candidate endpoint "
                "failed. Run `python main.py --probe-tidal` to see the exact "
                "status code each one returns."
            )
            if raise_on_error:
                raise PlaylistListingFailed(message)
            print(f"  [Tidal] {message}")
            return []

        print("  [Tidal] Found 0 playlists")
        return []

    def probe_endpoints(self, country_code: str = "US") -> None:
        """Diagnostic: hit every plausible 'my playlists' endpoint and report
        what the server says. Tidal's public API surface keeps moving, so this
        tells us which path this account/token actually accepts."""
        uid = self._user_id or self._try_user_id()
        print(f"\n  Token user id: {uid or 'UNRESOLVED'}")
        print(f"  Scopes granted: {self.token_scopes() or 'unknown'}\n")

        base = config.TIDAL_API_BASE
        tries: list[tuple[str, dict]] = [
            (f"{base}/playlists/me", {"countryCode": country_code}),
            (f"{base}/users/me", {}),
        ]
        if uid:
            tries += [
                (f"{base}/userCollections/{uid}/relationships/playlists",
                 {"countryCode": country_code, "include": "playlists"}),
                (f"{base}/userCollections/{uid}", {"countryCode": country_code}),
                (f"{base}/playlists", {"countryCode": country_code,
                                       "filter[r.owners.id]": uid}),
                (f"{base}/users/{uid}/relationships/playlists",
                 {"countryCode": country_code}),
            ]

        for url, params in tries:
            ok, status, body = self._probe(url, params)
            mark = "✓" if ok else "✗"
            snippet = json.dumps(body)[:180] if body else ""
            shown = url.replace(base, "")
            if params:
                shown += "?" + "&".join(f"{k}={v}" for k, v in params.items())
            print(f"  {mark} {status}  {shown}")
            if snippet:
                print(f"        {snippet}")

    def token_scopes(self) -> str:
        """Scopes encoded in the access token, for diagnostics."""
        try:
            payload = self.token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
        except (IndexError, ValueError, TypeError, binascii.Error):
            return ""
        scopes = claims.get("scope") or claims.get("scp") or ""
        return " ".join(scopes) if isinstance(scopes, list) else str(scopes)

    def _absolute(self, link: str) -> str:
        """Turn a JSON:API `links.next` value into an absolute URL."""
        if link.startswith("http"):
            return link
        if link.startswith("/"):
            origin = urlsplit(config.TIDAL_API_BASE)
            base = f"{origin.scheme}://{origin.netloc}"
            # Links may or may not repeat the /v2 prefix.
            if link.startswith("/v2/"):
                return base + link
            return urljoin(config.TIDAL_API_BASE + "/", link.lstrip("/"))
        return urljoin(config.TIDAL_API_BASE + "/", link)

    def get_playlist_track_ids(self, playlist_id: str) -> list[str]:
        """Return the track IDs currently in a Tidal playlist, in order."""
        track_ids: list[str] = []
        url = f"{config.TIDAL_API_BASE}/playlists/{playlist_id}/relationships/items"
        params: dict | None = {
            "countryCode": COUNTRY_CODE,
            "page[limit]": PLAYLIST_ITEMS_PAGE_LIMIT,
        }

        while url:
            data = self._get(url, params=params)
            for item in data.get("data", []):
                if item.get("type") == "tracks" and item.get("id") is not None:
                    track_ids.append(str(item["id"]))

            next_link = (data.get("links") or {}).get("next")
            url = self._absolute(next_link) if next_link else None
            params = None  # the next link already carries its params

        return track_ids

    def index_my_playlists_by_name(self, country_code: str = "US") -> dict[str, dict]:
        """Map lowercased playlist name → playlist dict for the current user.

        When two playlists share a name, the first one wins so repeated syncs
        keep targeting the same playlist.
        """
        index: dict[str, dict] = {}
        for p in self.get_my_playlists(country_code=country_code, raise_on_error=True):
            key = (p.get("name") or "").strip().lower()
            if key:
                index.setdefault(key, p)
        return index

    def get_playlist_description(self, playlist_id: str,
                                 country_code: str = "US") -> str:
        """Current description of a Tidal playlist ("" when unset/unreadable)."""
        ok, _, data = self._probe(
            f"{config.TIDAL_API_BASE}/playlists/{playlist_id}",
            {"countryCode": country_code},
        )
        if not ok:
            return ""
        return ((data.get("data") or {}).get("attributes") or {}).get("description") or ""

    def update_playlist(self, playlist_id: str, name: str | None = None,
                        description: str | None = None) -> None:
        """Update a playlist's metadata in place (JSON:API PATCH)."""
        attributes: dict = {}
        if name is not None:
            attributes["name"] = name
        if description is not None:
            attributes["description"] = description
        if not attributes:
            return
        payload = {"data": {"id": str(playlist_id), "type": "playlists",
                            "attributes": attributes}}
        self._patch(f"{config.TIDAL_API_BASE}/playlists/{playlist_id}", payload)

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

    def _try_add(self, url: str, chunk: list[str], log_errors: bool) -> int:
        """POST one batch of track ids. Returns 0 on success, else the HTTP status."""
        payload = {"data": [{"type": "tracks", "id": tid} for tid in chunk]}
        try:
            self._post(url, payload, log_errors=log_errors)
            return 0
        except requests.HTTPError as exc:
            return exc.response.status_code if exc.response is not None else -1

    def _add_bisect(self, url: str, chunk: list[str],
                    added: list[str], rejected: list[str]) -> None:
        """Add `chunk`, splitting it in halves when Tidal refuses it, so one
        bad track id only costs that track instead of the whole batch.
        Halves are sent in order, so playlist order is kept."""
        status = self._try_add(url, chunk, log_errors=False)
        if status == 0:
            added.extend(chunk)
            return
        if status in _FATAL_ADD_STATUSES:
            raise TrackAddFailed(
                f"Tidal refused to add tracks (HTTP {status}).",
                added=len(added), status=status)
        if len(chunk) == 1:
            rejected.extend(chunk)
            return
        mid = len(chunk) // 2
        self._add_bisect(url, chunk[:mid], added, rejected)
        self._add_bisect(url, chunk[mid:], added, rejected)

    def add_tracks_to_playlist(self, playlist_id: str,
                               track_ids: list[str]) -> tuple[int, list[str]]:
        """Add tracks to a playlist (batched, max 20 per request).

        Returns (added_count, rejected_ids). A batch that fails with a 5xx/4xx
        is retried with backoff (a fresh playlist sometimes isn't ready yet),
        then split to find and skip the individual track ids Tidal refuses.

        Raises TrackAddFailed only when the failure is not about specific
        tracks: auth errors, or a whole batch where not a single track goes in
        (the playlist itself is unusable or Tidal is down). `added` carries
        the count that made it before that.
        """
        url = f"{config.TIDAL_API_BASE}/playlists/{playlist_id}/relationships/items"
        added: list[str] = []
        rejected: list[str] = []
        for i in range(0, len(track_ids), 20):
            chunk = track_ids[i : i + 20]

            status = 0
            for attempt in range(ADD_RETRIES):
                status = self._try_add(url, chunk, log_errors=attempt == 0)
                if (status == 0 or status in _FATAL_ADD_STATUSES
                        or attempt == ADD_RETRIES - 1):
                    break
                wait = 1.5 * 2 ** attempt
                print(f"  [Tidal] Batch refused (HTTP {status}), retrying in {wait:.0f}s...")
                time.sleep(wait)

            if status == 0:
                added.extend(chunk)
            elif status in _FATAL_ADD_STATUSES:
                raise TrackAddFailed(
                    f"Tidal refused to add tracks (HTTP {status}) — the token "
                    f"may have expired or lack the playlists.write scope.",
                    added=len(added), status=status)
            else:
                print(f"  [Tidal] Still refused — checking the {len(chunk)} "
                      "track(s) in smaller groups to find the bad one(s)...")
                before_added, before_rejected = len(added), len(rejected)
                if len(chunk) == 1:
                    rejected.extend(chunk)
                else:
                    mid = len(chunk) // 2
                    self._add_bisect(url, chunk[:mid], added, rejected)
                    self._add_bisect(url, chunk[mid:], added, rejected)
                if len(chunk) > 1 and len(added) == before_added:
                    # Every track failed alone too: not a track problem.
                    del rejected[before_rejected:]
                    raise TrackAddFailed(
                        f"Tidal rejected every track in a batch of {len(chunk)} "
                        f"(HTTP {status}), even one at a time. The playlist may be "
                        f"at its {PLAYLIST_MAX_ITEMS:,}-item limit, or Tidal is "
                        f"having trouble with it right now.",
                        added=len(added), status=status)

            if i + 20 < len(track_ids):
                time.sleep(0.3)
        return len(added), rejected
