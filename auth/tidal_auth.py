"""Tidal OAuth 2.0 Authorization Code with PKCE flow."""

import hashlib
import base64
import secrets
import urllib.parse
import webbrowser

import requests

import config
from auth.oauth_server import wait_for_callback


def _generate_pkce() -> tuple[str, str]:
    """Generate PKCE code_verifier and code_challenge."""
    verifier = secrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authenticate() -> str:
    """
    Run the full Tidal OAuth + PKCE flow and return an access token.
    Opens the browser for user consent, captures the callback locally.
    """
    state = secrets.token_urlsafe(16)
    code_verifier, code_challenge = _generate_pkce()

    params = {
        "client_id": config.TIDAL_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.TIDAL_REDIRECT_URI,
        "scope": "user.read playlists.read playlists.write collection.read collection.write",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{config.TIDAL_AUTH_URL}?{urllib.parse.urlencode(params)}"

    print("\n[Tidal] Opening browser for authorization...")
    webbrowser.open(auth_url)

    code, returned_state = wait_for_callback(config.TIDAL_REDIRECT_URI)

    if not code:
        raise RuntimeError("Tidal authorization failed — no code received.")
    if returned_state != state:
        raise RuntimeError("Tidal OAuth state mismatch — possible CSRF.")

    # Exchange code for token
    resp = requests.post(
        config.TIDAL_TOKEN_URL,
        data={
            "client_id": config.TIDAL_CLIENT_ID,
            "client_secret": config.TIDAL_CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.TIDAL_REDIRECT_URI,
            "code_verifier": code_verifier,
        },
    )
    resp.raise_for_status()
    token_data = resp.json()

    print("[Tidal] Authenticated successfully.")
    return token_data["access_token"]
