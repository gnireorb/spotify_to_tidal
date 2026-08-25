#!/usr/bin/env python3
"""
Spotify → Tidal Playlist Transfer Tool

Usage:
    python main.py                    # Interactive: choose playlists to transfer
    python main.py --all              # Transfer ALL playlists
    python main.py --list             # Just list your Spotify playlists
    python main.py --playlist "Name"  # Transfer a specific playlist by name
"""

import argparse
import sys

from auth.spotify_auth import authenticate as spotify_auth
from auth.tidal_auth import authenticate as tidal_auth
from services.spotify_service import (
    SpotifyService,
    playlist_is_readable,
    playlist_track_total,
)
from services.tidal_service import TidalService
from transfer import transfer_playlist, print_summary


def _print_playlist(index: int, playlist: dict, user_id: str | None) -> None:
    """Print one playlist row, flagging ones Spotify no longer lets us read."""
    track_count = playlist_track_total(playlist) or "?"
    flag = "" if playlist_is_readable(playlist, user_id) else "  [locked]"
    print(f"  {index:>3}. {playlist['name']:<40} ({track_count} tracks){flag}")


def select_playlists(playlists: list[dict], user_id: str | None = None) -> list[dict]:
    """Interactive prompt to select which playlists to transfer."""
    print(f"\nYour Spotify playlists ({len(playlists)}):")
    print(f"{'-'*50}")
    for i, p in enumerate(playlists, 1):
        _print_playlist(i, p, user_id)

    print(f"\nEnter playlist numbers to transfer (comma-separated), 'all', or 'q' to quit:")
    choice = input("> ").strip().lower()

    if choice == "q":
        sys.exit(0)
    if choice == "all":
        return playlists

    try:
        indices = [int(x.strip()) - 1 for x in choice.split(",")]
        selected = [playlists[i] for i in indices if 0 <= i < len(playlists)]
        if not selected:
            print("No valid playlists selected.")
            sys.exit(1)
        return selected
    except (ValueError, IndexError):
        print("Invalid input.")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Transfer Spotify playlists to Tidal")
    parser.add_argument("--all", action="store_true", help="Transfer all playlists")
    parser.add_argument("--list", action="store_true", help="List Spotify playlists and exit")
    parser.add_argument("--playlist", type=str, help="Transfer a specific playlist by name")
    parser.add_argument("--country", type=str, default="US", help="Tidal country code (default: US)")
    args = parser.parse_args()

    # Override country code if specified
    if args.country:
        import services.tidal_service as ts
        ts.COUNTRY_CODE = args.country

    # ── Step 1: Authenticate with Spotify ──
    print("=" * 60)
    print("  Spotify → Tidal Playlist Transfer")
    print("=" * 60)

    spotify_token = spotify_auth()
    spotify = SpotifyService(spotify_token)

    user = spotify.get_current_user()
    user_id = user.get("id")
    print(f"  Logged in as: {user.get('display_name', 'Unknown')}")

    # ── Step 2: Get Spotify playlists ──
    playlists = spotify.get_playlists()
    locked = [p for p in playlists if not playlist_is_readable(p, user_id)]
    print(f"  Found {len(playlists)} playlists")

    if args.list:
        for i, p in enumerate(playlists, 1):
            _print_playlist(i, p, user_id)
        if locked:
            print(f"\n  [locked] = {len(locked)} playlist(s) you don't own — "
                  "Spotify stopped exposing their tracks in February 2026.")
        return

    # ── Step 3: Select playlists ──
    if args.playlist:
        selected = [p for p in playlists if p["name"].lower() == args.playlist.lower()]
        if not selected:
            print(f"  Playlist '{args.playlist}' not found.")
            sys.exit(1)
    elif args.all:
        selected = playlists
    else:
        selected = select_playlists(playlists, user_id)

    skipped = [p for p in selected if not playlist_is_readable(p, user_id)]
    if skipped:
        print(f"\n  Skipping {len(skipped)} playlist(s) you don't own "
              "(Spotify no longer exposes their tracks):")
        for p in skipped:
            print(f"    - {p['name']}")
        selected = [p for p in selected if playlist_is_readable(p, user_id)]

    if not selected:
        print("\n  Nothing left to transfer.")
        return

    print(f"\n  Will transfer {len(selected)} playlist(s)")

    # ── Step 4: Authenticate with Tidal ──
    tidal_token = tidal_auth()
    tidal = TidalService(tidal_token)

    print("  Tidal connection verified.")

    # ── Step 5: Transfer each playlist ──
    results = []
    for playlist in selected:
        result = transfer_playlist(spotify, tidal, playlist)
        results.append(result)

    # ── Step 6: Summary ──
    print_summary(results)
    print("\nDone!")


if __name__ == "__main__":
    main()
