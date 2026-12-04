# Spotify → Tidal Playlist Transfer

Transfer your Spotify playlists to Tidal using official APIs. Matches tracks via **ISRC** (International Standard Recording Code) for high accuracy, with a search-by-name fallback for unmatched tracks.

## How It Works

1. **Authenticate** with both Spotify and Tidal via OAuth (browser-based)
2. **Read** your Spotify playlists and extract track ISRCs
3. **Match** tracks on Tidal by ISRC (batch lookup, up to 20 at a time)
4. **Fallback** to Tidal search (name + artist) for tracks without ISRC matches
5. **Create** playlists on Tidal and add the matched tracks
6. **Report** a summary showing match rates and any unmatched tracks

## Prerequisites

### 1. Spotify Developer App
1. Go to [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Create an app → select **Web API**
3. Add `http://127.0.0.1:8888/callback/spotify` as a Redirect URI
4. Copy your **Client ID** and **Client Secret**

### 2. Tidal Developer App
1. Go to [Tidal Developer Dashboard](https://developer.tidal.com/dashboard)
2. Create an app
3. Add `http://127.0.0.1:8888/callback/tidal` as a Redirect URI
4. Allow all scopes
5. Copy your **Client ID** and **Client Secret**

### 3. Python 3.11+
```bash
pip install -r requirements.txt
```

## Setup

```bash
cp .env.example .env
```

Edit `.env` with your credentials:
```
SPOTIFY_CLIENT_ID=abc123...
SPOTIFY_CLIENT_SECRET=def456...
TIDAL_CLIENT_ID=ghi789...
TIDAL_CLIENT_SECRET=jkl012...
```

## Usage

```bash
# Interactive mode — choose which playlists to transfer
python main.py

# Transfer ALL playlists
python main.py --all

# Transfer a specific playlist by name
python main.py --playlist "My Playlist Name"

# Just list your Spotify playlists
python main.py --list

# Use a different country code (default: US)
python main.py --country GB

# Don't skip playlists over 10,000 tracks; add the first 10,000 instead
python main.py --ignore-limit
```

### Sync mode (re-runs without duplicates)

`--sync` reuses the Tidal playlist that has the same name and adds only the
tracks missing from it, instead of creating a new playlist every run.

```bash
# Pick playlists to sync — ones already on Tidal are marked [on Tidal]
python main.py --sync

# Sync every playlist you own
python main.py --sync --all

# Sync one playlist
python main.py --sync --playlist "Chill Vibes"

# See what would change without writing anything to Tidal
python main.py --sync --all --dry-run
```

## Example Output

### Transfer

A default run creates a new Tidal playlist for each selected Spotify playlist:

```
============================================================
Transferring: Chill Vibes
============================================================
  Found 47 tracks on Spotify
  Tracks with ISRC: 47/47
  ISRC matches found: 43
  Search fallback matches: 3
  Unmatched tracks: 1
  Quality breakdown:
    MAX           9 tracks  (20%)
    HIGH         37 tracks  (80%)
  [Tidal] Created playlist: Chill Vibes (8c1d2e4f-0b6a-4c3e-9d7f-2a5b6c7d8e9f)
  Added 46 tracks to Tidal playlist.

  ⚠ Unmatched tracks (1):
    - Some Obscure Track — Unknown Artist

======================================================================
TRANSFER SUMMARY
======================================================================
Playlist                  Total  ISRC  Srch  Miss   MAX  HIGH  STD
------------------------- ----- ----- ----- -----  ---- ----- ----
Chill Vibes                  47    43     3     1     9    37    0
------------------------- ----- ----- ----- -----  ---- ----- ----
TOTAL                        47    43     3     1     9    37    0

Overall match rate: 97.9%
Quality: 20% MAX · 80% HIGH · 0% Standard
```

### Sync

A `--sync` run where Tidal refuses one of the new tracks:

```
============================================================
Syncing: Chill Vibes
============================================================
  Existing Tidal playlist found (8c1d2e4f-0b6a-4c3e-9d7f-2a5b6c7d8e9f)
  Found 47 tracks on Spotify
  Tracks with ISRC: 47/47
  ISRC matches found: 43
  Search fallback matches: 3
  Unmatched tracks: 1
  Quality breakdown:
    MAX           9 tracks  (20%)
    HIGH         37 tracks  (80%)
  Tidal playlist currently has 40 tracks
  Already on Tidal: 40 · New to add: 6
  [Tidal] POST https://openapi.tidal.com/v2/playlists/8c1d2e4f-0b6a-4c3e-9d7f-2a5b6c7d8e9f/relationships/items → 500: {"errors":[...]}
  [Tidal] Batch refused (HTTP 500), retrying in 2s...
  [Tidal] Batch refused (HTTP 500), retrying in 3s...
  [Tidal] Still refused — checking the 6 track(s) in smaller groups to find the bad one(s)...
  Added 5 track(s) to Tidal playlist.
  ⚠ Tidal refused 1 track(s) — skipped. They are usually not available in your account's country (see --country):
    - https://tidal.com/browse/track/123456789

  ⚠ Unmatched tracks (1):
    - Some Obscure Track — Unknown Artist

======================================================================
SYNC SUMMARY
======================================================================
Playlist                     Spotify   New   Had  Miss  Action
---------------------------- ------- ----- ----- -----  --------------
Chill Vibes                       47     5    40     1  updated
Road Trip                        112     0   112     0  up-to-date
---------------------------- ------- ----- ----- -----  --------------
TOTAL                            159     5   152     1

Match rate: 99.4% · 5 new track(s) added · 152 already present
```

## Project Structure

```
├── main.py                  # CLI entry point
├── config.py                # Environment config
├── transfer.py              # Track matching, transfer and sync logic
├── api/
│   ├── app.py               # FastAPI backend for the web UI
│   └── state.py             # Session state; tokens saved to .tokens.json
├── auth/
│   ├── oauth_server.py      # Local HTTP server for OAuth callbacks
│   ├── spotify_auth.py      # Spotify OAuth flow
│   └── tidal_auth.py        # Tidal OAuth + PKCE flow
├── services/
│   ├── spotify_service.py   # Spotify API client
│   └── tidal_service.py     # Tidal API v2 client
├── web/                     # React + Vite + Tailwind frontend
│   └── src/
│       ├── App.jsx
│       └── components/      # PlaylistGrid, TransferModal, TidalManager, ...
├── .env.example             # Template for credentials
├── requirements.txt
└── README.md
```

## Limitations

- **10,000 tracks per Tidal playlist** — Tidal refuses to grow a playlist past that. A Spotify playlist with more than 10,000 tracks is skipped before any matching starts; split it on Spotify to transfer it, or pass `--ignore-limit` to add its first 10,000 matched tracks.
- **Only your own playlists** — since [February 2026](https://developer.spotify.com/documentation/web-api/references/changes/february-2026) Spotify no longer exposes the tracks of playlists you don't own or collaborate on
- **No playback transfer** — Tidal's API doesn't support playback control
- **Match accuracy** — ISRC matching is ~90-98% accurate depending on catalog overlap; search fallback catches most remaining tracks
- **Rate limits** — Both APIs have rate limits; the tool handles retries automatically
- **Tidal catalog availability** — Some tracks may not exist on Tidal's catalog in your region. Track ids are looked up for the `--country` you pass (default `US`), so use your account's country, for example `--country BR`. Tracks Tidal refuses to add are skipped and listed at the end of each playlist.
