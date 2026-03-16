"""Spotify OAuth 2.0 Authorization Code flow."""

import base64
import secrets
import urllib.parse
import webbrowser

import requests

import config
from auth.oauth_server import wait_for_callback


def authenticate() -> str:
    """
    Run the full Spotify OAuth flow and return an access token.
    Opens the browser for user consent, captures the callback locally.
    """
    state = secrets.token_urlsafe(16)

    params = {
        "client_id": config.SPOTIFY_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        "scope": "user-library-read playlist-read-private playlist-read-collaborative",
        "state": state,
    }
    auth_url = f"{config.SPOTIFY_AUTH_URL}?{urllib.parse.urlencode(params)}"

    print("\n[Spotify] Opening browser for authorization...")
    webbrowser.open(auth_url)

    code, returned_state = wait_for_callback(config.SPOTIFY_REDIRECT_URI)

    if not code:
        raise RuntimeError("Spotify authorization failed — no code received.")
    if returned_state != state:
        raise RuntimeError("Spotify OAuth state mismatch — possible CSRF.")

    # Exchange code for token
    credentials = base64.b64encode(
        f"{config.SPOTIFY_CLIENT_ID}:{config.SPOTIFY_CLIENT_SECRET}".encode()
    ).decode()

    resp = requests.post(
        config.SPOTIFY_TOKEN_URL,
        headers={
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        },
    )
    resp.raise_for_status()
    token_data = resp.json()

    print("[Spotify] Authenticated successfully.")
    return token_data["access_token"]
