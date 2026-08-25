"""In-memory session state for single-user local app, with file-based token persistence."""

import datetime
import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

import tidalapi

_TOKEN_FILE = Path(__file__).parent.parent / ".tokens.json"


def _load_tokens() -> dict:
    try:
        if _TOKEN_FILE.exists():
            return json.loads(_TOKEN_FILE.read_text())
    except Exception:
        pass
    return {}


def _save_tokens(data: dict) -> None:
    try:
        _TOKEN_FILE.write_text(json.dumps(data))
    except Exception as e:
        print(f"  [State] Failed to save tokens: {e}")


def _restore_tidalapi_session(saved: dict) -> tidalapi.Session | None:
    """Try to restore a tidalapi session from saved token data."""
    td = saved.get("tidalapi")
    if not td:
        return None
    try:
        session = tidalapi.Session()
        expiry = datetime.datetime.fromisoformat(td["expiry_time"]) if td.get("expiry_time") else None
        ok = session.load_oauth_session(
            token_type=td.get("token_type", "Bearer"),
            access_token=td["access_token"],
            refresh_token=td.get("refresh_token"),
            expiry_time=expiry,
            is_pkce=td.get("is_pkce", True),
        )
        if ok and session.check_login():
            print(f"  [State] Restored tidalapi session")
            return session
        print(f"  [State] tidalapi session restore failed (check_login={ok})")
    except Exception as e:
        print(f"  [State] tidalapi restore error: {e}")
    return None


@dataclass
class TransferProgress:
    task_id: str = ""
    status: str = "idle"  # idle, running, done, error
    playlist_name: str = ""
    total_tracks: int = 0
    processed_tracks: int = 0
    matched_tracks: int = 0
    unmatched_tracks: int = 0
    quality: dict = field(default_factory=lambda: {"MAX": 0, "HIGH": 0, "STANDARD": 0})
    unmatched_list: list = field(default_factory=list)
    error: str = ""
    tidal_playlist_id: str = ""


@dataclass
class AppState:
    spotify_token: str | None = None
    tidal_token: str | None = None
    tidal_user_id: str | None = None
    tidal_country_code: str = "US"
    spotify_user: str | None = None
    spotify_user_id: str | None = None
    spotify_state: str = ""
    tidal_state: str = ""
    tidal_code_verifier: str = ""
    transfers: dict = field(default_factory=dict)  # task_id -> TransferProgress

    # tidalapi session (for full API access including playlist listing)
    tidalapi_session: tidalapi.Session | None = field(default=None, repr=False)
    tidalapi_link_login: object | None = field(default=None, repr=False)

    def __post_init__(self):
        saved = _load_tokens()
        if saved:
            self.spotify_token = saved.get("spotify_token")
            self.tidal_token = saved.get("tidal_token")
            self.tidal_user_id = saved.get("tidal_user_id")
            self.tidal_country_code = saved.get("tidal_country_code", "US")
            self.spotify_user = saved.get("spotify_user")
            self.spotify_user_id = saved.get("spotify_user_id")
            if self.spotify_token or self.tidal_token:
                print(f"  [State] Restored tokens from {_TOKEN_FILE.name}")
            self.tidalapi_session = _restore_tidalapi_session(saved)

    def persist(self):
        data = {
            "spotify_token": self.spotify_token,
            "tidal_token": self.tidal_token,
            "tidal_user_id": self.tidal_user_id,
            "tidal_country_code": self.tidal_country_code,
            "spotify_user": self.spotify_user,
            "spotify_user_id": self.spotify_user_id,
        }
        if self.tidalapi_session and self.tidalapi_session.check_login():
            data["tidalapi"] = {
                "token_type": self.tidalapi_session.token_type,
                "access_token": self.tidalapi_session.access_token,
                "refresh_token": self.tidalapi_session.refresh_token,
                "expiry_time": self.tidalapi_session.expiry_time.isoformat() if self.tidalapi_session.expiry_time else None,
                "is_pkce": getattr(self.tidalapi_session, "is_pkce", True),
            }
        _save_tokens(data)

    @property
    def spotify_connected(self) -> bool:
        return self.spotify_token is not None

    @property
    def tidal_connected(self) -> bool:
        return self.tidal_token is not None

    @property
    def tidalapi_connected(self) -> bool:
        return self.tidalapi_session is not None and self.tidalapi_session.check_login()

    def new_transfer(self, playlist_name: str) -> TransferProgress:
        task_id = secrets.token_urlsafe(8)
        t = TransferProgress(task_id=task_id, playlist_name=playlist_name)
        self.transfers[task_id] = t
        return t


state = AppState()
