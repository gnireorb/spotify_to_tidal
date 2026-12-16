"""Core transfer logic: Spotify playlists → Tidal."""

import html

from services.spotify_service import (
    PlaylistNotAccessible,
    SpotifyService,
    playlist_track_total,
)
from services.tidal_service import PLAYLIST_MAX_ITEMS, TidalService, TrackAddFailed

# Tidal rejects overly long descriptions; keep well under the limit.
MAX_DESCRIPTION_LEN = 500


def clean_description(raw: str | None) -> str:
    """Normalize a Spotify playlist description for Tidal.

    Spotify returns descriptions HTML-escaped (&amp;, &#x27;, ...), which would
    otherwise be written to Tidal literally.
    """
    text = html.unescape(raw or "").strip()
    if len(text) > MAX_DESCRIPTION_LEN:
        text = text[: MAX_DESCRIPTION_LEN - 1].rstrip() + "…"
    return text


def _empty_result(name: str) -> dict:
    return {"name": name, "total": 0, "matched": 0, "search_matched": 0,
            "unmatched": 0, "quality": {}}


def resolve_tracks(tidal: TidalService, spotify_tracks: list[dict]) -> dict:
    """
    Match Spotify tracks against the Tidal catalog: ISRC first, search as
    fallback. Returns the matched Tidal track IDs in playlist order plus
    match/quality stats.
    """
    tracks_with_isrc = [t for t in spotify_tracks if t.get("isrc")]
    isrcs = [t["isrc"].upper() for t in tracks_with_isrc]
    print(f"  Tracks with ISRC: {len(tracks_with_isrc)}/{len(spotify_tracks)}")

    isrc_to_tidal_id = tidal.lookup_tracks_by_isrc(isrcs) if isrcs else {}
    print(f"  ISRC matches found: {len(isrc_to_tidal_id)}")

    tidal_track_ids: list[str] = []
    quality_counts = {"MAX": 0, "HIGH": 0, "STANDARD": 0}
    unmatched: list[dict] = []
    search_matched_count = 0

    for track in spotify_tracks:
        isrc = (track.get("isrc") or "").upper()

        # Try ISRC match first
        if isrc and isrc in isrc_to_tidal_id:
            match = isrc_to_tidal_id[isrc]
            tidal_track_ids.append(str(match["id"]))
            quality_counts[match["quality"]] += 1
            continue

        # Fallback: search by name + first artist
        artist = track["artists"][0] if track["artists"] else ""
        match = tidal.search_track(track["name"], artist)
        if match:
            tidal_track_ids.append(str(match["id"]))
            quality_counts[match["quality"]] += 1
            search_matched_count += 1
        else:
            unmatched.append(track)

    print(f"  Search fallback matches: {search_matched_count}")
    print(f"  Unmatched tracks: {len(unmatched)}")

    matched_total = len(tidal_track_ids)
    if matched_total:
        print("  Quality breakdown:")
        for tier in ("MAX", "HIGH", "STANDARD"):
            count = quality_counts[tier]
            if count:
                pct = (count / matched_total) * 100
                print(f"    {tier:<10} {count:>4} tracks  ({pct:.0f}%)")

    return {
        "ids": tidal_track_ids,
        "isrc_matched": len(isrc_to_tidal_id),
        "search_matched": search_matched_count,
        "unmatched": unmatched,
        "quality": quality_counts,
    }


def _print_unmatched(unmatched: list[dict]) -> None:
    if not unmatched:
        return
    print(f"\n  ⚠ Unmatched tracks ({len(unmatched)}):")
    for t in unmatched[:20]:
        artists_str = ", ".join(t["artists"])
        print(f"    - {t['name']} — {artists_str}")
    if len(unmatched) > 20:
        print(f"    ... and {len(unmatched) - 20} more")


def _print_rejected(rejected: list[str]) -> None:
    """List track ids Tidal refused to add (usually not playable in your region)."""
    if not rejected:
        return
    print(f"  ⚠ Tidal refused {len(rejected)} track(s) — skipped. They are "
          "usually not available in your account's country (see --country):")
    for tid in rejected[:20]:
        print(f"    - https://tidal.com/browse/track/{tid}")
    if len(rejected) > 20:
        print(f"    ... and {len(rejected) - 20} more")


def _too_big(track_count: int, ignore_limit: bool = False) -> bool:
    """Playlists over Tidal's limit are skipped whole, before any matching:
    they could never be copied in full, and matching 10k+ tracks takes ages.
    With ignore_limit the playlist goes ahead and is trimmed to fit later."""
    if track_count <= PLAYLIST_MAX_ITEMS:
        return False
    if ignore_limit:
        print(f"  {track_count:,} tracks is over Tidal's {PLAYLIST_MAX_ITEMS:,}-track "
              f"limit — continuing anyway (--ignore-limit); only the first "
              f"{PLAYLIST_MAX_ITEMS:,} will be added.")
        return False
    print(f"  Skipping — {track_count:,} tracks is over Tidal's "
          f"{PLAYLIST_MAX_ITEMS:,}-track playlist limit. Split it on Spotify "
          "to transfer it.")
    return True


def _fit_to_capacity(to_add: list[str], current_count: int,
                     label: str = "playlist") -> tuple[list[str], int]:
    """Trim an add-list to Tidal's 10,000-item ceiling.

    Tidal rejects (or silently drops) anything past the limit, so it's better
    to say up front how many tracks won't fit than to let the API 400 halfway.
    """
    capacity = PLAYLIST_MAX_ITEMS - current_count
    if len(to_add) <= capacity:
        return to_add, 0

    dropped = len(to_add) - max(capacity, 0)
    if capacity <= 0:
        print(f"  ⚠ Tidal {label} is full ({current_count:,} of "
              f"{PLAYLIST_MAX_ITEMS:,} items) — {dropped} track(s) can't be added.")
        return [], dropped
    print(f"  ⚠ Only {capacity} slot(s) left before Tidal's "
          f"{PLAYLIST_MAX_ITEMS:,}-item limit — adding {capacity}, "
          f"skipping {dropped}.")
    return to_add[:capacity], dropped


def _plan_description(tidal: TidalService, existing: dict | None,
                      description: str) -> str | None:
    """Decide whether the Tidal description needs updating.

    Returns the text to write, or None to leave it alone. An empty Spotify
    description never wipes an existing Tidal one — that text was probably
    written on the Tidal side and losing it silently would be worse than
    leaving the two slightly out of sync.
    """
    if not existing:
        return None  # create_playlist() already sets it

    current = existing.get("description")
    if current is None:  # listing didn't include it — fetch on demand
        current = tidal.get_playlist_description(existing["id"])
        existing["description"] = current

    if description == (current or ""):
        return None
    if not description:
        print("  Description: empty on Spotify — keeping the Tidal one.")
        return None

    print(f"  Description changed: {(current or '(empty)')[:40]!r} → {description[:40]!r}")
    return description


def sync_playlist(
    spotify: SpotifyService,
    tidal: TidalService,
    playlist: dict,
    tidal_index: dict[str, dict],
    dry_run: bool = False,
    ignore_limit: bool = False,
) -> dict:
    """
    Sync a Spotify playlist into Tidal *incrementally*.

    Unlike transfer_playlist(), this reuses an existing Tidal playlist with the
    same name and only appends tracks that aren't in it yet — so running it
    repeatedly doesn't create duplicates. Tracks you added on the Tidal side are
    left alone; nothing is ever deleted.
    """
    playlist_name = playlist["name"]
    playlist_id = playlist["id"]
    description = clean_description(playlist.get("description"))

    print(f"\n{'='*60}")
    print(f"Syncing: {playlist_name}")
    print(f"{'='*60}")

    too_big_result = {**_empty_result(playlist_name), "added": 0, "already": 0,
                      "description_updated": False, "over_limit": 0,
                      "action": "too big", "too_big": True}
    if _too_big(playlist_track_total(playlist), ignore_limit):
        return {**too_big_result, "total": playlist_track_total(playlist)}

    existing = tidal_index.get(playlist_name.strip().lower())
    if existing:
        print(f"  Existing Tidal playlist found ({existing['id']})")
    else:
        print("  No Tidal playlist with this name — it will be created.")

    # 1. Fetch all tracks from Spotify
    try:
        spotify_tracks = spotify.get_playlist_tracks(playlist_id)
    except PlaylistNotAccessible:
        print("  Skipping — Spotify no longer exposes the tracks of playlists "
              "you don't own or collaborate on.")
        return {**_empty_result(playlist_name), "added": 0, "already": 0, "description_updated": False, "over_limit": 0, "action": "skipped"}

    print(f"  Found {len(spotify_tracks)} tracks on Spotify")
    if not spotify_tracks:
        print("  Skipping empty playlist.")
        return {**_empty_result(playlist_name), "added": 0, "already": 0, "description_updated": False, "over_limit": 0, "action": "empty"}
    if not playlist_track_total(playlist) and _too_big(len(spotify_tracks), ignore_limit):
        return {**too_big_result, "total": len(spotify_tracks)}

    # 2. Match against the Tidal catalog
    resolved = resolve_tracks(tidal, spotify_tracks)

    # 3. Diff against what's already in the Tidal playlist
    current_ids: list[str] = []
    if existing:
        current_ids = tidal.get_playlist_track_ids(existing["id"])
        print(f"  Tidal playlist currently has {len(current_ids)} tracks")

    seen = set(current_ids)
    to_add: list[str] = []
    for tid in resolved["ids"]:
        if tid in seen:
            continue
        seen.add(tid)
        to_add.append(tid)

    already = len(resolved["ids"]) - len(to_add)
    print(f"  Already on Tidal: {already} · New to add: {len(to_add)}")

    to_add, over_limit = _fit_to_capacity(to_add, len(current_ids))

    # 4. Description drift
    desc_action = _plan_description(tidal, existing, description)

    # 5. Apply
    action = "up-to-date"
    if dry_run:
        action = "created (dry-run)" if not existing else (
            "would add" if to_add else ("desc only" if desc_action else "up-to-date"))
        print("  [dry-run] Nothing was written to Tidal.")
    elif not to_add and not desc_action and existing:
        if over_limit:
            action = "full"
        else:
            print("  Nothing to do — already in sync.")
    elif not resolved["ids"] and not existing:
        print("  No tracks matched — skipping playlist creation.")
        action = "no matches"
    else:
        target_id = existing["id"] if existing else tidal.create_playlist(
            name=playlist_name, description=description)
        if not existing:
            tidal_index[playlist_name.strip().lower()] = {
                "id": target_id, "name": playlist_name, "tracks": 0,
                "description": description}
        if desc_action is not None:
            tidal.update_playlist(target_id, description=desc_action)
            existing["description"] = desc_action
            print("  Updated playlist description on Tidal.")
        added_count = len(to_add)
        if to_add:
            try:
                added_count, rejected = tidal.add_tracks_to_playlist(target_id, to_add)
                print(f"  Added {added_count} track(s) to Tidal playlist.")
                _print_rejected(rejected)
            except TrackAddFailed as exc:
                added_count = exc.added
                over_limit += len(to_add) - added_count
                print(f"  ⚠ {exc}")
                print(f"  Added {added_count} of {len(to_add)} track(s) before "
                      "stopping; moving on to the next playlist.")
        to_add = to_add[:added_count]  # only its length is used below
        if not existing:
            action = "created"
        elif to_add:
            action = "updated +desc" if desc_action else "updated"
        else:
            action = "desc updated"
        if over_limit:
            action = "partial" if to_add or desc_action else "full"

    _print_unmatched(resolved["unmatched"])

    return {
        "name": playlist_name,
        "total": len(spotify_tracks),
        "matched": resolved["isrc_matched"],
        "search_matched": resolved["search_matched"],
        "unmatched": len(resolved["unmatched"]),
        "quality": resolved["quality"],
        "added": len(to_add),
        "already": already,
        "description_updated": desc_action is not None,
        "over_limit": over_limit,
        "action": action,
    }


def print_sync_summary(results: list[dict], dry_run: bool = False) -> None:
    """Summary table for sync runs — highlights what actually changed."""
    print(f"\n{'='*70}")
    print("SYNC SUMMARY" + ("  (dry run — nothing was written)" if dry_run else ""))
    print(f"{'='*70}")
    print(f"{'Playlist':<28} {'Spotify':>7} {'New':>5} {'Had':>5} {'Miss':>5}  {'Action':<14}")
    print(f"{'-'*28} {'-'*7} {'-'*5} {'-'*5} {'-'*5}  {'-'*14}")

    total_all = total_added = total_already = total_miss = 0
    for r in results:
        print(
            f"{r['name'][:27]:<28} {r['total']:>7} {r.get('added', 0):>5} "
            f"{r.get('already', 0):>5} {r['unmatched']:>5}  {r.get('action', ''):<14}"
        )
        if r.get("too_big"):
            continue  # not attempted, keep it out of the totals and match rate
        total_all += r["total"]
        total_added += r.get("added", 0)
        total_already += r.get("already", 0)
        total_miss += r["unmatched"]

    print(f"{'-'*28} {'-'*7} {'-'*5} {'-'*5} {'-'*5}  {'-'*14}")
    print(f"{'TOTAL':<28} {total_all:>7} {total_added:>5} {total_already:>5} {total_miss:>5}")

    if total_all:
        pct = ((total_all - total_miss) / total_all) * 100
        over = sum(r.get("over_limit", 0) for r in results)
        desc_n = sum(1 for r in results if r.get("description_updated"))
        line = (f"\nMatch rate: {pct:.1f}% · {total_added} new track(s) added · "
                f"{total_already} already present")
        if desc_n:
            line += f" · {desc_n} description(s) updated"
        print(line)
        if over:
            print(f"⚠ {over} track(s) skipped: Tidal caps playlists at "
                  f"{PLAYLIST_MAX_ITEMS:,} items. Split the Spotify playlist "
                  "to transfer the rest.")


def transfer_playlist(
    spotify: SpotifyService,
    tidal: TidalService,
    playlist: dict,
    ignore_limit: bool = False,
) -> dict:
    """
    Transfer a single Spotify playlist to Tidal (always creates a new playlist).

    Returns a summary dict with counts of matched, search_matched,
    and unmatched tracks. Use sync_playlist() instead when re-running against
    playlists you've already transferred.
    """
    playlist_name = playlist["name"]
    playlist_id = playlist["id"]
    description = clean_description(playlist.get("description"))

    print(f"\n{'='*60}")
    print(f"Transferring: {playlist_name}")
    print(f"{'='*60}")

    if _too_big(playlist_track_total(playlist), ignore_limit):
        return {**_empty_result(playlist_name), "total": playlist_track_total(playlist),
                "too_big": True}

    # 1. Fetch all tracks from Spotify
    try:
        spotify_tracks = spotify.get_playlist_tracks(playlist_id)
    except PlaylistNotAccessible:
        print("  Skipping — Spotify no longer exposes the tracks of playlists "
              "you don't own or collaborate on.")
        return _empty_result(playlist_name)
    print(f"  Found {len(spotify_tracks)} tracks on Spotify")

    if not spotify_tracks:
        print("  Skipping empty playlist.")
        return _empty_result(playlist_name)
    if not playlist_track_total(playlist) and _too_big(len(spotify_tracks), ignore_limit):
        return {**_empty_result(playlist_name), "total": len(spotify_tracks),
                "too_big": True}

    # 2. Match against the Tidal catalog (ISRC, then search fallback)
    resolved = resolve_tracks(tidal, spotify_tracks)
    tidal_track_ids = resolved["ids"]

    # 3. Create Tidal playlist and add tracks
    tidal_track_ids, over_limit = _fit_to_capacity(tidal_track_ids, 0, "playlist")
    if tidal_track_ids:
        tidal_playlist_id = tidal.create_playlist(
            name=playlist_name,
            description=description,
        )
        try:
            added, rejected = tidal.add_tracks_to_playlist(tidal_playlist_id, tidal_track_ids)
            print(f"  Added {added} tracks to Tidal playlist.")
            _print_rejected(rejected)
        except TrackAddFailed as exc:
            print(f"  ⚠ {exc}")
            print(f"  Added {exc.added} of {len(tidal_track_ids)} track(s).")
    else:
        print("  No tracks matched — skipping playlist creation.")

    # 4. Report unmatched
    _print_unmatched(resolved["unmatched"])

    return {
        "name": playlist_name,
        "total": len(spotify_tracks),
        "matched": resolved["isrc_matched"],
        "search_matched": resolved["search_matched"],
        "unmatched": len(resolved["unmatched"]),
        "quality": resolved["quality"],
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
            + ("  too big, skipped" if r.get("too_big") else "")
        )
        if r.get("too_big"):
            continue  # not attempted, keep it out of the totals and match rate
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
