"""Core transfer logic: Spotify playlists → Tidal."""

from services.spotify_service import PlaylistNotAccessible, SpotifyService
from services.tidal_service import TidalService


def transfer_playlist(
    spotify: SpotifyService,
    tidal: TidalService,
    playlist: dict,
) -> dict:
    """
    Transfer a single Spotify playlist to Tidal.

    Returns a summary dict with counts of matched, search_matched,
    and unmatched tracks.
    """
    playlist_name = playlist["name"]
    playlist_id = playlist["id"]
    description = playlist.get("description", "") or ""

    print(f"\n{'='*60}")
    print(f"Transferring: {playlist_name}")
    print(f"{'='*60}")

    # 1. Fetch all tracks from Spotify
    try:
        spotify_tracks = spotify.get_playlist_tracks(playlist_id)
    except PlaylistNotAccessible:
        print("  Skipping — Spotify no longer exposes the tracks of playlists "
              "you don't own or collaborate on.")
        return {"name": playlist_name, "total": 0, "matched": 0,
                "search_matched": 0, "unmatched": 0, "quality": {}}
    print(f"  Found {len(spotify_tracks)} tracks on Spotify")

    if not spotify_tracks:
        print("  Skipping empty playlist.")
        return {"name": playlist_name, "total": 0, "matched": 0, "search_matched": 0, "unmatched": 0, "quality": {}}

    # 2. Batch ISRC lookup on Tidal
    tracks_with_isrc = [t for t in spotify_tracks if t.get("isrc")]
    isrcs = [t["isrc"].upper() for t in tracks_with_isrc]
    print(f"  Tracks with ISRC: {len(tracks_with_isrc)}/{len(spotify_tracks)}")

    isrc_to_tidal_id = tidal.lookup_tracks_by_isrc(isrcs) if isrcs else {}
    print(f"  ISRC matches found: {len(isrc_to_tidal_id)}")

    # 3. Resolve each track (preserving order, tracking quality)
    tidal_track_ids = []
    quality_counts = {"MAX": 0, "HIGH": 0, "STANDARD": 0}
    unmatched = []
    search_matched_count = 0

    for track in spotify_tracks:
        isrc = (track.get("isrc") or "").upper()

        # Try ISRC match first
        if isrc and isrc in isrc_to_tidal_id:
            match = isrc_to_tidal_id[isrc]
            tidal_track_ids.append(match["id"])
            quality_counts[match["quality"]] += 1
            continue

        # Fallback: search by name + first artist
        artist = track["artists"][0] if track["artists"] else ""
        match = tidal.search_track(track["name"], artist)
        if match:
            tidal_track_ids.append(match["id"])
            quality_counts[match["quality"]] += 1
            search_matched_count += 1
        else:
            unmatched.append(track)

    print(f"  Search fallback matches: {search_matched_count}")
    print(f"  Unmatched tracks: {len(unmatched)}")

    matched_total = len(tidal_track_ids)
    if matched_total:
        print(f"  Quality breakdown:")
        for tier in ("MAX", "HIGH", "STANDARD"):
            count = quality_counts[tier]
            if count:
                pct = (count / matched_total) * 100
                print(f"    {tier:<10} {count:>4} tracks  ({pct:.0f}%)")

    # 4. Create Tidal playlist and add tracks
    if tidal_track_ids:
        tidal_playlist_id = tidal.create_playlist(
            name=playlist_name,
            description=f"Transferred from Spotify. {description}".strip(),
        )
        tidal.add_tracks_to_playlist(tidal_playlist_id, tidal_track_ids)
        print(f"  Added {len(tidal_track_ids)} tracks to Tidal playlist.")
    else:
        print("  No tracks matched — skipping playlist creation.")

    # 5. Report unmatched
    if unmatched:
        print(f"\n  ⚠ Unmatched tracks ({len(unmatched)}):")
        for t in unmatched[:20]:
            artists_str = ", ".join(t["artists"])
            print(f"    - {t['name']} — {artists_str}")
        if len(unmatched) > 20:
            print(f"    ... and {len(unmatched) - 20} more")

    return {
        "name": playlist_name,
        "total": len(spotify_tracks),
        "matched": len(isrc_to_tidal_id),
        "search_matched": search_matched_count,
        "unmatched": len(unmatched),
        "quality": quality_counts,
    }


def print_summary(results: list[dict]) -> None:
    """Print a summary table of all transferred playlists."""
    print(f"\n{'='*70}")
    print("TRANSFER SUMMARY")
    print(f"{'='*70}")
    print(f"{'Playlist':<25} {'Total':>5} {'ISRC':>5} {'Srch':>5} {'Miss':>5}  {'MAX':>4} {'HIGH':>5} {'STD':>4}")
    print(f"{'-'*25} {'-'*5} {'-'*5} {'-'*5} {'-'*5}  {'-'*4} {'-'*5} {'-'*4}")

    total_all = total_matched = total_search = total_miss = 0
    total_quality = {"MAX": 0, "HIGH": 0, "STANDARD": 0}
    for r in results:
        name = r["name"][:24]
        q = r.get("quality", {})
        print(
            f"{name:<25} {r['total']:>5} {r['matched']:>5} {r['search_matched']:>5} {r['unmatched']:>5}"
            f"  {q.get('MAX', 0):>4} {q.get('HIGH', 0):>5} {q.get('STANDARD', 0):>4}"
        )
        total_all += r["total"]
        total_matched += r["matched"]
        total_search += r["search_matched"]
        total_miss += r["unmatched"]
        for tier in total_quality:
            total_quality[tier] += q.get(tier, 0)

    print(f"{'-'*25} {'-'*5} {'-'*5} {'-'*5} {'-'*5}  {'-'*4} {'-'*5} {'-'*4}")
    print(
        f"{'TOTAL':<25} {total_all:>5} {total_matched:>5} {total_search:>5} {total_miss:>5}"
        f"  {total_quality['MAX']:>4} {total_quality['HIGH']:>5} {total_quality['STANDARD']:>4}"
    )

    if total_all > 0:
        pct = ((total_matched + total_search) / total_all) * 100
        print(f"\nOverall match rate: {pct:.1f}%")

    matched_total = sum(total_quality.values())
    if matched_total > 0:
        max_pct = (total_quality['MAX'] / matched_total) * 100
        high_pct = (total_quality['HIGH'] / matched_total) * 100
        std_pct = (total_quality['STANDARD'] / matched_total) * 100
        print(f"Quality: {max_pct:.0f}% MAX · {high_pct:.0f}% HIGH · {std_pct:.0f}% Standard")
