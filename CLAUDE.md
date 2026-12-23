# CLAUDE.md

Guidance for Claude Code (and other contributors) working on **mstageditor**, a macOS audio tag
editor for DJ MP3 libraries (Serato users), inspired by Metatogger. Original implementation; no
proprietary code or assets.

## Stack
- Python 3.11+, **mutagen** (tags), **PySide6** (Qt 6 GUI), **httpx** (async HTTP), **pytest**.
- Packaging: **py2app** (`setup.py`) -> `dist/Tagger.app`.
- ffmpeg is only needed by the test-suite to generate sample audio.

## Commands
```bash
pip install -r requirements.txt
python app.py [files/folders]                  # run GUI
QT_QPA_PLATFORM=offscreen pytest -q -p no:asyncio   # all tests (no network needed)
python setup.py py2app                         # build macOS .app (on a Mac)
```

## Layout
| Path | Purpose |
|---|---|
| `tagcore.py` | Format-independent tag model (`Track`), read/write MP3 (ID3), M4A (MP4 atoms), WMA (ASF); safe save, backups, rename-from-tags |
| `serato.py` | **Read-only** Serato parser: GEOB `Serato Markers2` (cues, loops, colour, BPM lock) and legacy `Serato Markers_` |
| `lookup/` | Online identification: `normalize` (title/version/filename parsing), `scoring` (confidence), `releases` (original-year + artwork priority), `sources` (MusicBrainz, Cover Art Archive, iTunes, Discogs), `http` (rate limit, retry, sqlite/disk cache), `service` (orchestration), `config` |
| `app.py` | PySide6 GUI: table, Tags / Lookup / Serato tabs, async `LookupWorker` (QThread + asyncio) |
| `tests/` | pytest; `test_lookup.py` contains `FakeNet`, a fake MusicBrainz/CAA/iTunes server via `httpx.MockTransport` |

## Invariants — do not break
1. **Never write to a file except on an explicit user Save.** Lookup/Apply only change in-memory `Track.tags`.
2. **Safe writes**: `tagcore.save` tags a temp copy in the same folder, re-reads it, then `os.replace`. Optional backup to `.tagger-backup/`.
3. **Preserve unrelated metadata**: only managed frames are rewritten. Serato GEOB frames, TBPM, TKEY, UFID, TXXX must survive byte-for-byte (tested). Keep the file's ID3 version (Serato writes v2.4); new tags get v2.3; call `update_to_v23()` before saving v2.3 so TDRC becomes TYER.
4. **Serato data is read-only.** Format is reverse-engineered (community docs, e.g. Holzhaus/serato-tags); do not write it without real-file test fixtures.
5. **Original year**: earliest dated, official, non-compilation, non-DJ-mix release of the *matched recording*. Remixes/live versions are separate recordings → their own year. If not established, the year is `None` and shown as **"Unknown"** — never guess, never write "Unknown" to a file. iTunes dates are never used as the original year.
6. **Version safety**: a remix/extended/live/club mismatch caps the score at `mismatch_cap` (< medium threshold), so it is never auto-applied. Low-confidence ("manual") matches are only applied after the user picks one in *View Alternative Matches*.
7. **Row colours**: blue = loaded/nothing to save, red = unsaved changes, green = saved (`Track.status`).
8. **MusicBrainz etiquette**: ≤1 req/s, meaningful User-Agent (`LookupConfig.user_agent` — set a real contact before release), honour 503/Retry-After. Cache everything (`~/Library/Caches/Tagger`).

## Field mapping (UI label → storage)
Title, Artist, Album, Album Artist, Year, Track Number, Genre, Comment, Remixer (TPE4 / ©… REMIXER / WM/ModifiedBy),
Grouping (TIT1 + GRP1 / ©grp / WM/ContentGroupDescription), Label (TPUB / LABEL / WM/Publisher),
Rating 0–5 (POPM / RATING / WM/SharedUserRating). Disc number/total intentionally not shown.

## Config
`~/Library/Application Support/Tagger/lookup.json` (see `lookup/config.py`): thresholds (high 90 / medium 75),
weights, rate intervals, timeouts, cache TTL. Discogs token via env `DISCOGS_TOKEN` (never stored in the file).

## Testing conventions
- Every lookup rule gets a FakeNet test; no live network in the suite.
- Real-API smoke checks are manual (MusicBrainz throttles shared IPs).
- When fixing a real-world mismatch, add a regression test reproducing the MusicBrainz data shape
  (see `test_many_unmerged_compilation_copies`).

## Known gaps / next steps
- Not verified on real Serato-exported files or on macOS hardware (py2app build, signing, notarisation).
- Live MusicBrainz validation was limited by rate-limiting from the dev sandbox.
- Ideas: AcoustID fingerprinting (chromaprint) for files with no usable tags; write TDOR/TORY original-date frame; batch progress bar/cancel; Serato cue writing (needs real fixtures).
