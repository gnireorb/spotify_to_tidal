#!/usr/bin/env python3
"""
Spotify → Tidal Playlist Transfer Tool

Usage:
    python main.py                    # Interactive: choose playlists to transfer
    python main.py --all              # Transfer ALL playlists
    python main.py --list             # Just list your Spotify playlists
    python main.py --playlist "Name"  # Transfer a specific playlist by name
    python main.py --sync             # Incremental sync: reuse existing Tidal
                                      # playlists, add only what's missing
    python main.py --sync --all       # Sync every playlist you own
    python main.py --sync --dry-run   # Show what would change, write nothing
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
from transfer import transfer_playlist, sync_playlist, print_summary, print_sync_summary
from services.tidal_service import PlaylistListingFailed


def _print_playlist(index: int, playlist: dict, user_id: str | None,
                    tidal_index: dict[str, dict] | None = None) -> None:
    """Print one playlist row, flagging ones Spotify no longer lets us read."""
    track_count = playlist_track_total(playlist) or "?"
    flag = "" if playlist_is_readable(playlist, user_id) else "  [locked]"
    if tidal_index is not None and playlist["name"].strip().lower() in tidal_index:
        flag += "  [on Tidal]"
    print(f"  {index:>3}. {playlist['name']:<40} ({track_count} tracks){flag}")


def select_playlists(playlists: list[dict], user_id: str | None = None,
                     tidal_index: dict[str, dict] | None = None) -> list[dict]:
    """Interactive prompt to select which playlists to transfer."""
    print(f"\nYour Spotify playlists ({len(playlists)}):")
    print(f"{'-'*50}")
    for i, p in enumerate(playlists, 1):
        _print_playlist(i, p, user_id, tidal_index)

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
    parser.add_argument("--sync", action="store_true",
                        help="Incremental sync: reuse the Tidal playlist with the same "
                             "name and add only missing tracks (no duplicates)")
    parser.add_argument("--dry-run", action="store_true",
                        help="With --sync: report what would change without writing to Tidal")
    parser.add_argument("--ignore-limit", action="store_true",
                        help="Don't skip playlists over Tidal's 10,000-track limit; "
                             "add the first 10,000 matched tracks instead")
    parser.add_argument("--probe-tidal", action="store_true",
                        help="Diagnostic: authenticate with Tidal and report which "
                             "playlist-listing endpoints your token can reach")
    args = parser.parse_args()

    if args.dry_run and not args.sync:
        parser.error("--dry-run only makes sense together with --sync")

    if args.country:
        import services.tidal_service as ts
        ts.COUNTRY_CODE = args.country

    if args.probe_tidal:
        print("=" * 60)
        print("  Tidal endpoint probe")
        print("=" * 60)
        TidalService(tidal_auth()).probe_endpoints(country_code=args.country)
        return

    # ── Step 1: Authenticate with Spotify ──
    print("=" * 60)
    print("  Spotify → Tidal Playlist " + ("Sync" if args.sync else "Transfer"))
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

    # ── Step 3: In sync mode, connect to Tidal first so we know what's there ──
    tidal = None
    tidal_index: dict[str, dict] = {}
    if args.sync:
        tidal_token = tidal_auth()
        tidal = TidalService(tidal_token)
        print("  Tidal connection verified.")
        try:
            tidal_index = tidal.index_my_playlists_by_name(country_code=args.country)
        except PlaylistListingFailed as exc:
            print(f"\n  ✗ {exc}")
            print("    Sync needs to read your existing Tidal playlists — without that "
                  "it would create duplicates.")
            print("    Check that your app on developer.tidal.com allows the "
                  "user.read, playlists.read and collection.read scopes, then run "
                  "again to re-consent.")
            print("    Or use `python main.py --all` to force a fresh transfer.")
            sys.exit(1)
        print(f"  {len(tidal_index)} existing Tidal playlist(s) available for sync")

    # ── Step 4: Select playlists ──
    if args.playlist:
        selected = [p for p in playlists if p["name"].lower() == args.playlist.lower()]
        if not selected:
            print(f"  Playlist '{args.playlist}' not found.")
            sys.exit(1)
    elif args.all:
        selected = playlists
    else:
        selected = select_playlists(playlists, user_id, tidal_index if args.sync else None)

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

    verb = "sync" if args.sync else "transfer"
    print(f"\n  Will {verb} {len(selected)} playlist(s)"
          + ("  [dry run]" if args.dry_run else ""))

    # ── Step 5: Authenticate with Tidal (non-sync path) ──
    if tidal is None:
        tidal_token = tidal_auth()
        tidal = TidalService(tidal_token)
        print("  Tidal connection verified.")

    # ── Step 6: Process each playlist ──
    results = []
    for playlist in selected:
        try:
            if args.sync:
                result = sync_playlist(spotify, tidal, playlist, tidal_index,
                                       dry_run=args.dry_run,
                                       ignore_limit=args.ignore_limit)
            else:
                result = transfer_playlist(spotify, tidal, playlist,
                                           ignore_limit=args.ignore_limit)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # keep going: one bad playlist isn't the run
            print(f"  ✗ Failed on '{playlist['name']}': "
                  f"{exc.__class__.__name__}: {exc}")
            result = {"name": playlist["name"], "total": 0, "matched": 0,
                      "search_matched": 0, "unmatched": 0, "quality": {},
                      "added": 0, "already": 0, "description_updated": False,
                      "over_limit": 0, "action": "FAILED"}
        results.append(result)

    # ── Step 7: Summary ──
    if args.sync:
        print_sync_summary(results, dry_run=args.dry_run)
    else:
        print_summary(results)
    print("\nDone!")


if __name__ == "__main__":
    main()
