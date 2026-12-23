# mstageditor — MS MP3 Tag Editor

A macOS audio tag editor for DJ libraries (MP3 / M4A AAC+ALAC / WMA), built with Python, mutagen and PySide6.
It reads Serato data and can look tracks up online: it finds the **original** release year and the
correct artwork from MusicBrainz, the Cover Art Archive, Discogs and iTunes.

![screenshot](screenshot.png)

## Features
- Load files and folders (including drag and drop) into an editable tag table. You can edit many tracks at once from the side panel.
- **Row colours:** blue = loaded, red = unsaved edits, green = saved.
- **Fields:** Title, Artist, Album, Album Artist, Year, Track Number, Genre, Comment, **Remixer, Grouping, Label, Rating**
- Cover art: shown, replaced or removed. Rename files from tags (%Track Number% - %Artist% - %Title%).
- **Safe saves:** files are only written when you click Save. The app writes a temporary copy, checks it, then swaps it in. It can also back up the original to `.tagger-backup/` first.
- **Serato (read-only):** hot cues (slot, time, name, colour), saved loops, track colour, BPM lock, BPM and key, from `Serato Markers2` and the older `Serato Markers_`. Saving tags never changes Serato's data.
- **Online lookup** (Lookup tab): Lookup Metadata · Find Album Artwork · View Alternative Matches · Apply Metadata · Save Changes

## How the lookup works
1. **Build the search query.** Artist and title come from the tags. If the tags are empty or junk (e.g. "Track 01"), they are parsed from the filename (`01 - Artist - Title (Extended Mix)`, `Artist_-_Title_[www.site]`, ...). Version info is pulled out: remix (and who remixed it), extended, club, radio edit, live, remaster, dub, instrumental, plus featured artists. If the title doesn't say "remix" but the Remixer tag (TPE4) is filled in, the track is treated as a remix.
2. **Search MusicBrainz.** If the file has a MusicBrainz ID or an ISRC, those are checked first. If none of the close matches has a non-compilation release, a second search excludes compilations.
3. **Score every candidate (0–100).** It compares title, artist (ignoring accents and featured artists), version, duration and album, and an ISRC or MusicBrainz ID match overrides the rest. If the version differs (remix vs. original, extended vs. radio...), the score is capped below "medium", so a remix is never silently replaced by the original. Thresholds are configurable: **≥90 high · 75–89 medium · <75 manual check**. A high match is only selected automatically if it clearly beats the runner-up.
4. **Find the original year.** For the top matches, the app fetches every release of the recording, ignores bootlegs, compilations and DJ mixes, and takes the earliest date. It then reports what that first release was: *Original single / album / EP release*, *Remix – first released on …*, or *Live recording …*. Later reissues and remasters are noted but ignored. A remix is its own MusicBrainz recording, so it gets the remix's own year. If a recording only appears on compilations, the app checks duplicate MusicBrainz entries of the same song. If it still can't tell, it shows **Unknown** and never guesses. Dates from iTunes are never used as the original year.
5. **Pick artwork** in this order: original single → original studio album → another release of the same recording → (iTunes 1200×1200 / Discogs) → compilations last. Images of 600 px or more are preferred, and downloads are cached.
6. **Fall back** to Discogs (needs `DISCOGS_TOKEN`) and then iTunes when MusicBrainz has no medium-or-better match.

Network handling: async requests, timeouts, retries that back off on 503/429 and honour Retry-After, per-service rate limits (MusicBrainz ≤ 1 request/s), a local cache of API responses in sqlite and of images on disk (`~/Library/Caches/Tagger`). Config file: `~/Library/Application Support/Tagger/lookup.json`.

## Run on macOS
```bash
brew install python@3.11 ffmpeg       # ffmpeg is only needed for the tests
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py ~/Music/DJ
QT_QPA_PLATFORM=offscreen pytest -q -p no:asyncio
```
Before using MusicBrainz heavily, set a real contact address in `user_agent` in the config (MusicBrainz asks for this).

## Package as an .app
```bash
pip install py2app && python setup.py py2app     # -> dist/Tagger.app
codesign --deep --force -s - dist/Tagger.app     # ad-hoc sign; use a Developer ID + notarytool to distribute
```

## Where each field is stored
| Field | MP3 (ID3) | M4A | WMA |
|---|---|---|---|
| Year | TDRC (v2.4) / TYER (v2.3) | ©day | WM/Year |
| Remixer | TPE4 | ----:com.apple.iTunes:REMIXER | WM/ModifiedBy |
| Grouping | TIT1 (+GRP1) | ©grp | WM/ContentGroupDescription |
| Label | TPUB | ----:com.apple.iTunes:LABEL | WM/Publisher |
| Rating 0–5 | POPM | ----:com.apple.iTunes:RATING | WM/SharedUserRating |
| Artwork | APIC (front cover) | covr | WM/Picture |

## Not verified yet
- Built and tested on Linux with the Qt offscreen renderer, **not on a Mac**. The .app build, signing and the native look haven't been tried.
- The Serato parser is based on community reverse-engineering and tested with files built to that format, **not files exported by Serato itself**. Please test with your own tracks.
- Live MusicBrainz testing was limited because MusicBrainz rate-limits the shared IP of the build environment. The automated tests use a fake server.

See `CLAUDE.md` for the architecture and the rules contributors must follow.
