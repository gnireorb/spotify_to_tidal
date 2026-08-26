"""FastAPI backend for Spotify → Tidal playlist sync UI."""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import base64
import hashlib
import json
import secrets
import urllib.parse
import time

import requests
from fastapi import FastAPI, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, JSONResponse
from sse_starlette.sse import EventSourceResponse

import tidalapi

import config
from api.state import state, TransferProgress
from services.spotify_service import (
    PlaylistNotAccessible,
    SpotifyAPIError,
    SpotifyService,
    playlist_is_readable,
    playlist_track_total,
)
from services.tidal_service import TidalService

app = FastAPI(title="Music Library Sync")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_URL = "http://localhost:5173"


# ── Status ──────────────────────────────────────────────────────

@app.get("/api/status")
def get_status():
    return {
        "spotify": {
            "connected": state.spotify_connected,
            "user": state.spotify_user,
        },
        "tidal": {
            "connected": state.tidal_connected,
            "fullAccess": state.tidalapi_connected,
        },
    }


# ── Spotify OAuth ───────────────────────────────────────────────

@app.get("/api/auth/spotify")
def spotify_auth_start():
    state.spotify_state = secrets.token_urlsafe(16)
    params = {
        "client_id": config.SPOTIFY_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        "scope": "user-library-read playlist-read-private playlist-read-collaborative",
        "state": state.spotify_state,
    }
    url = f"{config.SPOTIFY_AUTH_URL}?{urllib.parse.urlencode(params)}"
    return RedirectResponse(url)


@app.get("/callback")
def spotify_callback(code: str = "", state_param: str = "", error: str = ""):
    if error:
        return RedirectResponse(f"{FRONTEND_URL}?error=spotify:{error}")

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

    if not resp.ok:
        return RedirectResponse(f"{FRONTEND_URL}?error=spotify:token_exchange_failed")

    token_data = resp.json()
    state.spotify_token = token_data["access_token"]

    user_resp = requests.get(
        f"{config.SPOTIFY_API_BASE}/me",
        headers={"Authorization": f"Bearer {state.spotify_token}"},
    )
    if user_resp.ok:
        me = user_resp.json()
        state.spotify_user = me.get("display_name", "Unknown")
        state.spotify_user_id = me.get("id")

    state.persist()
    return RedirectResponse(f"{FRONTEND_URL}?spotify=connected")


# ── Tidal OAuth (PKCE) ─────────────────────────────────────────

@app.get("/api/auth/tidal")
def tidal_auth_start():
    state.tidal_state = secrets.token_urlsafe(16)

    verifier = secrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    state.tidal_code_verifier = verifier

    params = {
        "client_id": config.TIDAL_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.TIDAL_REDIRECT_URI,
        "scope": "user.read playlists.read playlists.write collection.read collection.write",
        "state": state.tidal_state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = f"{config.TIDAL_AUTH_URL}?{urllib.parse.urlencode(params)}"
    return RedirectResponse(url)


@app.get("/callback/tidal")
def tidal_callback(code: str = "", state_param: str = "", error: str = ""):
    if error:
        return RedirectResponse(f"{FRONTEND_URL}?error=tidal:{error}")

    resp = requests.post(
        config.TIDAL_TOKEN_URL,
        data={
            "client_id": config.TIDAL_CLIENT_ID,
            "client_secret": config.TIDAL_CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.TIDAL_REDIRECT_URI,
            "code_verifier": state.tidal_code_verifier,
        },
    )

    if not resp.ok:
        return RedirectResponse(f"{FRONTEND_URL}?error=tidal:token_exchange_failed")

    token_data = resp.json()
    state.tidal_token = token_data["access_token"]
    # Log full token response keys for debugging
    print(f"  [Tidal] Token response keys: {list(token_data.keys())}")
    print(f"  [Tidal] Token response (sans token): { {k: v for k, v in token_data.items() if k != 'access_token'} }")

    # Try to get user ID from token response
    user_info = token_data.get("user", {})
    if isinstance(user_info, dict) and user_info.get("userId"):
        state.tidal_user_id = str(user_info["userId"])
    else:
        # Fallback: decode the JWT access token to get uid
        try:
            payload_b64 = state.tidal_token.split(".")[1]
            # Add padding
            payload_b64 += "=" * (4 - len(payload_b64) % 4)
            jwt_payload = json.loads(base64.b64decode(payload_b64))
            print(f"  [Tidal] JWT payload keys: {list(jwt_payload.keys())}")
            uid = jwt_payload.get("uid") or jwt_payload.get("sub") or jwt_payload.get("userId")
            if uid:
                state.tidal_user_id = str(uid)
            cc = jwt_payload.get("cc")
            if cc:
                state.tidal_country_code = cc
                print(f"  [Tidal] Country code from JWT: {cc}")
        except Exception as e:
            print(f"  [Tidal] JWT decode failed: {e}")

    print(f"  [Tidal] Stored user_id: {state.tidal_user_id}")
    state.persist()
    return RedirectResponse(f"{FRONTEND_URL}?tidal=connected")


# ── Disconnect ──────────────────────────────────────────────────

@app.post("/api/disconnect/{service}")
def disconnect(service: str):
    if service == "spotify":
        state.spotify_token = None
        state.spotify_user = None
        state.spotify_user_id = None
    elif service == "tidal":
        state.tidal_token = None
        state.tidal_user_id = None
    state.persist()
    return {"ok": True}


# ── Playlists ───────────────────────────────────────────────────

@app.get("/api/playlists")
def get_playlists():
    if not state.spotify_connected:
        return JSONResponse({"error": "Spotify not connected"}, status_code=401)

    spotify = SpotifyService(state.spotify_token)
    playlists = spotify.get_playlists()

    # Liked Songs as a special entry at the top
    liked_count = spotify.get_liked_count()
    result = [
        {
            "id": "__liked__",
            "name": "\u2764\uFE0F Liked Songs",
            "tracks": liked_count,
            "image": "",
            "owner": "You",
            "is_liked": True,
            "readable": True,
        }
    ]

    result.extend(
        {
            "id": p["id"],
            "name": p["name"],
            "tracks": playlist_track_total(p),
            "image": (p.get("images") or [{}])[0].get("url", ""),
            "owner": p.get("owner", {}).get("display_name", ""),
            "readable": playlist_is_readable(p, state.spotify_user_id),
        }
        for p in playlists
    )
    return result


# ── Transfer ────────────────────────────────────────────────────

def _run_transfer(playlist: dict, progress: TransferProgress):
    """Background task that runs the transfer and updates progress in-place."""
    try:
        spotify = SpotifyService(state.spotify_token)
        tidal = TidalService(state.tidal_token)

        progress.status = "running"

        # Fetch Spotify tracks
        if playlist["id"] == "__liked__":
            tracks = spotify.get_liked_tracks()
        else:
            tracks = spotify.get_playlist_tracks(playlist["id"])
        progress.total_tracks = len(tracks)

        if not tracks:
            progress.status = "done"
            return

        # ISRC batch lookup
        tracks_with_isrc = [t for t in tracks if t.get("isrc")]
        isrcs = [t["isrc"].upper() for t in tracks_with_isrc]
        isrc_to_tidal = tidal.lookup_tracks_by_isrc(isrcs) if isrcs else {}

        # Resolve each track in order
        tidal_track_ids = []
        quality_counts = {"MAX": 0, "HIGH": 0, "STANDARD": 0}
        unmatched = []

        for i, track in enumerate(tracks):
            isrc = (track.get("isrc") or "").upper()

            if isrc and isrc in isrc_to_tidal:
                match = isrc_to_tidal[isrc]
                tidal_track_ids.append(match["id"])
                quality_counts[match["quality"]] += 1
            else:
                artist = track["artists"][0] if track["artists"] else ""
                match = tidal.search_track(track["name"], artist)
                if match:
                    tidal_track_ids.append(match["id"])
                    quality_counts[match["quality"]] += 1
                else:
                    unmatched.append({
                        "name": track["name"],
                        "artists": ", ".join(track["artists"]),
                    })

            progress.processed_tracks = i + 1
            progress.matched_tracks = len(tidal_track_ids)
            progress.unmatched_tracks = len(unmatched)
            progress.quality = quality_counts.copy()
            progress.unmatched_list = unmatched.copy()

        # Create playlist and add tracks
        if tidal_track_ids:
            tidal_playlist_id = tidal.create_playlist(
                name=playlist["name"],
                description=playlist.get("description", "") or "",
            )
            tidal.add_tracks_to_playlist(tidal_playlist_id, tidal_track_ids)
            progress.tidal_playlist_id = tidal_playlist_id

        progress.status = "done"

    except PlaylistNotAccessible:
        progress.status = "error"
        progress.error = (
            "Spotify no longer allows reading this playlist's tracks. Since "
            "February 2026 only playlists you own or collaborate on can be "
            "exported. Tip: duplicate it into your own library on Spotify, "
            "then sync the copy."
        )
    except SpotifyAPIError as e:
        progress.status = "error"
        progress.error = str(e)
    except Exception as e:
        progress.status = "error"
        progress.error = str(e)


@app.post("/api/transfer")
def start_transfer(body: dict, background_tasks: BackgroundTasks):
    if not state.spotify_connected or not state.tidal_connected:
        return JSONResponse({"error": "Both services must be connected"}, status_code=401)

    playlist_id = body.get("playlist_id")
    playlist_name = body.get("playlist_name", "")

    progress = state.new_transfer(playlist_name)
    background_tasks.add_task(
        _run_transfer,
        {"id": playlist_id, "name": playlist_name},
        progress,
    )

    return {"task_id": progress.task_id}


@app.get("/api/transfer/{task_id}")
def get_transfer_status(task_id: str):
    progress = state.transfers.get(task_id)
    if not progress:
        return JSONResponse({"error": "Task not found"}, status_code=404)

    return {
        "task_id": progress.task_id,
        "status": progress.status,
        "playlist_name": progress.playlist_name,
        "total_tracks": progress.total_tracks,
        "processed_tracks": progress.processed_tracks,
        "matched_tracks": progress.matched_tracks,
        "unmatched_tracks": progress.unmatched_tracks,
        "quality": progress.quality,
        "unmatched_list": progress.unmatched_list,
        "error": progress.error,
        "tidal_playlist_id": progress.tidal_playlist_id,
    }


@app.get("/api/transfer/{task_id}/stream")
async def transfer_stream(task_id: str):
    """SSE endpoint that streams transfer progress."""
    progress = state.transfers.get(task_id)
    if not progress:
        return JSONResponse({"error": "Task not found"}, status_code=404)

    async def event_generator():
        while True:
            data = {
                "status": progress.status,
                "total_tracks": progress.total_tracks,
                "processed_tracks": progress.processed_tracks,
                "matched_tracks": progress.matched_tracks,
                "unmatched_tracks": progress.unmatched_tracks,
                "quality": progress.quality,
                "unmatched_list": progress.unmatched_list,
                "error": progress.error,
                "tidal_playlist_id": progress.tidal_playlist_id,
            }
            yield {"event": "progress", "data": json.dumps(data)}

            if progress.status in ("done", "error"):
                break

            await asyncio.sleep(0.5)

    return EventSourceResponse(event_generator())


# ── Transfer history ────────────────────────────────────────────

@app.get("/api/transfers")
def get_transfers():
    return [
        {
            "task_id": t.task_id,
            "status": t.status,
            "playlist_name": t.playlist_name,
            "total_tracks": t.total_tracks,
            "matched_tracks": t.matched_tracks,
            "unmatched_tracks": t.unmatched_tracks,
            "quality": t.quality,
        }
        for t in state.transfers.values()
    ]


# ── Tidal Full Access (device code auth via tidalapi) ─────────

@app.post("/api/auth/tidal-full")
def tidal_full_auth_start():
    """Start device code flow for full Tidal API access."""
    session = tidalapi.Session()
    link_login = session.get_link_login()
    state.tidalapi_session = session
    state.tidalapi_link_login = link_login
    return {
        "verification_uri": f"https://{link_login.verification_uri_complete}",
        "user_code": link_login.user_code,
        "expires_in": link_login.expires_in,
    }


@app.post("/api/auth/tidal-full/poll")
def tidal_full_auth_poll():
    """Poll to check if device code auth completed (non-blocking)."""
    if not state.tidalapi_session or not state.tidalapi_link_login:
        return JSONResponse({"error": "No pending auth"}, status_code=400)
    try:
        ll = state.tidalapi_link_login
        sess = state.tidalapi_session
        # Direct token exchange — non-blocking, no sleep
        resp = requests.post(sess.config.api_oauth2_token, {
            "client_id": sess.config.client_id,
            "client_secret": sess.config.client_secret,
            "device_code": ll.device_code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "scope": "r_usr w_usr w_sub",
        })
        if resp.ok:
            sess.process_auth_token(resp.json(), is_pkce_token=False)
            state.tidalapi_link_login = None
            state.persist()
            print(f"  [Tidal] Full access authenticated via device code")
            return {"status": "authenticated"}
        data = resp.json()
        if data.get("error") == "expired_token":
            state.tidalapi_link_login = None
            return {"status": "expired"}
        return {"status": "pending"}
    except Exception as e:
        print(f"  [Tidal] poll error: {e}")
        return {"status": "pending", "detail": str(e)}


# ── Tidal Playlists (manage / delete) ──────────────────────────

@app.get("/api/tidal/playlists")
def get_tidal_playlists():
    # Prefer tidalapi session (has full r_usr access)
    if state.tidalapi_connected:
        try:
            user = state.tidalapi_session.user
            playlists = user.playlists()
            print(f"  [Tidal] tidalapi found {len(playlists)} playlists")
            return [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "tracks": p.num_tracks if hasattr(p, 'num_tracks') else getattr(p, 'number_of_tracks', 0),
                }
                for p in playlists
            ]
        except Exception as e:
            print(f"  [Tidal] tidalapi playlist listing failed: {e}")
    # Fallback: v2 API (limited)
    if not state.tidal_connected:
        return JSONResponse({"error": "Tidal not connected"}, status_code=401)
    tidal = TidalService(state.tidal_token)
    return tidal.get_my_playlists(user_id=state.tidal_user_id, country_code=state.tidal_country_code)


@app.get("/api/tidal/playlists/{playlist_id}/tracks")
def get_tidal_playlist_tracks(playlist_id: str):
    """Fetch tracks for a Tidal playlist with audio quality info."""
    if not state.tidalapi_connected:
        return JSONResponse({"error": "Tidal full access not connected"}, status_code=401)
    try:
        playlist = state.tidalapi_session.playlist(playlist_id)
        tracks = playlist.tracks()
        quality_map = {
            "HI_RES_LOSSLESS": "MAX",
            "HI_RES": "MAX",
            "LOSSLESS": "LOSSLESS",
            "HIGH": "HIGH",
            "LOW": "STANDARD",
        }
        result = []
        summary = {"MAX": 0, "LOSSLESS": 0, "HIGH": 0, "STANDARD": 0}
        for t in tracks:
            q = getattr(t, "audio_quality", None) or "HIGH"
            tier = quality_map.get(q, "HIGH")
            summary[tier] += 1
            artist_names = ", ".join(a.name for a in t.artists) if hasattr(t, 'artists') and t.artists else getattr(t, 'artist', {}).name if hasattr(getattr(t, 'artist', None), 'name') else ""
            result.append({
                "id": str(t.id),
                "name": t.name,
                "artist": artist_names,
                "duration": t.duration,
                "quality": tier,
                "raw_quality": q,
            })
        return {"tracks": result, "summary": summary}
    except Exception as e:
        print(f"  [Tidal] track listing failed: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/debug/tidal-playlists")
def debug_tidal_playlists():
    """Try multiple endpoints to find the right one for listing user playlists."""
    if not state.tidal_connected:
        return JSONResponse({"error": "Tidal not connected"}, status_code=401)

    headers = {
        "Authorization": f"Bearer {state.tidal_token}",
        "Content-Type": "application/vnd.api+json",
        "Accept": "application/vnd.api+json",
    }

    endpoints = [
        f"{config.TIDAL_API_BASE}/playlists",
        f"{config.TIDAL_API_BASE}/playlists/me",
        f"{config.TIDAL_API_BASE}/users/me/playlists",
        f"{config.TIDAL_API_BASE}/my-collection/playlists",
        f"{config.TIDAL_API_BASE}/userPlaylists",
    ]

    results = {}
    for url in endpoints:
        try:
            resp = requests.get(url, headers=headers, params={"limit": 5})
            results[url] = {
                "status": resp.status_code,
                "body": resp.text[:500] if resp.text else "",
            }
        except Exception as e:
            results[url] = {"status": "error", "body": str(e)}

    return results


@app.delete("/api/tidal/playlists/{playlist_id}")
def delete_tidal_playlist(playlist_id: str):
    # Prefer tidalapi (has r_usr scope for delete)
    if state.tidalapi_connected:
        try:
            from tidalapi.playlist import UserPlaylist
            p = UserPlaylist(state.tidalapi_session, playlist_id)
            ok = p.delete()
            print(f"  [Tidal] tidalapi delete {playlist_id}: {ok}")
            return {"ok": ok}
        except Exception as e:
            print(f"  [Tidal] tidalapi delete failed: {e}")
    # Fallback: v2 API
    if not state.tidal_connected:
        return JSONResponse({"error": "Tidal not connected"}, status_code=401)
    tidal = TidalService(state.tidal_token)
    tidal.delete_playlist(playlist_id)
    return {"ok": True}


@app.delete("/api/tidal/playlists")
def delete_all_tidal_playlists():
    # Prefer tidalapi for listing + deleting
    if state.tidalapi_connected:
        try:
            user = state.tidalapi_session.user
            playlists = user.playlists()
            deleted = 0
            errors = []
            for p in playlists:
                try:
                    p.delete()
                    deleted += 1
                    print(f"  [Tidal] Deleted: {p.name}")
                    time.sleep(0.3)
                except Exception as e:
                    errors.append({"name": p.name, "error": str(e)})
            return {"deleted": deleted, "errors": errors, "total": len(playlists)}
        except Exception as e:
            print(f"  [Tidal] tidalapi bulk delete failed: {e}")
            return JSONResponse({"error": str(e)}, status_code=500)
    # Fallback: v2 API
    if not state.tidal_connected:
        return JSONResponse({"error": "Tidal not connected"}, status_code=401)
    tidal = TidalService(state.tidal_token)
    playlists = tidal.get_my_playlists()
    deleted = 0
    errors = []
    for p in playlists:
        try:
            tidal.delete_playlist(p["id"])
            deleted += 1
            time.sleep(0.3)
        except Exception as e:
            errors.append({"name": p["name"], "error": str(e)})
    return {"deleted": deleted, "errors": errors, "total": len(playlists)}
