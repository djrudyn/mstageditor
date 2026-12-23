# CLAUDE.md

Guidance for Claude Code (and other contributors) working on **mstageditor**, a macOS audio tag
editor for DJ MP3 libraries (Serato users), inspired by Metatogger. Original implementation; no
proprietary code or assets.

## Stack
- Python 3.11+, **mutagen** (tags), **PySide6** (Qt 6 GUI), **httpx** (async HTTP), **pytest**.
- Packaging: **PyInstaller** via `build_dmg.sh` -> `dist/MS Tag Editor.app` + `dist/MSTagEditor.dmg` (ad-hoc signed).
  CI: `.github/workflows/build-dmg.yml` builds Intel (`macos-15-intel`) and Apple Silicon (`macos-14`) DMGs.
- Target user machine: **Intel MacBook (x86_64)**, Python 3.12 from python.org (no Homebrew available).
- ffmpeg is only needed by the test-suite to generate sample audio.

## Commands
```bash
source .venv/bin/activate && python -m pip install -r requirements.txt
python app.py [files/folders]                  # run GUI
QT_QPA_PLATFORM=offscreen python -m pytest -q -p no:asyncio   # all tests (no network; ffmpeg needed for sample audio)
./build_dmg.sh                                 # build .app + DMG (on a Mac)
```

## Layout
| Path | Purpose |
|---|---|
| `tagcore.py` | Format-independent tag model (`Track`), read/write MP3 (ID3), M4A (MP4 atoms), WMA (ASF); safe save, rename-from-tags (`format_name` uses `%Label%` patterns) |
| `textcase.py` | Case Fix: smart Title Case (keeps DJ/VIP/UK/II/AC/DC, McCartney, lower-case feat./vs./x) and ALL CAPS |
| `serato.py` | Serato parser: GEOB `Serato Markers2` (cues, loops, colour, BPM lock) and legacy `Serato Markers_`; the only write is **cue renaming** (`rename_cues_payload`, `apply_cue_renames`, `can_rename`) |
| `lookup/` | Online identification: `normalize` (title/version/filename parsing), `scoring` (confidence), `releases` (original-year + artwork priority), `sources` (MusicBrainz, Cover Art Archive, iTunes, Discogs), `http` (rate limit, retry, sqlite/disk cache), `service` (orchestration), `config` |
| `app.py` | PySide6 GUI: track table (checkbox column, movable/resizable columns persisted in QSettings), Tags / Lookup / Serato tabs, `CaseFixDialog`, drag-and-drop `RenameDialog` (block palette → pattern, presets), async `LookupWorker` (QThread + asyncio) |
| `build_dmg.sh` | One-command macOS build: venv → tests → PyInstaller .app → ad-hoc codesign → DMG with Applications link |
| `tests/` | pytest; `test_lookup.py` contains `FakeNet`, a fake MusicBrainz/CAA/iTunes server via `httpx.MockTransport` |

## Invariants — do not break
1. **Never write to a file except on an explicit user Save.** Lookup/Apply only change in-memory `Track.tags`.
2. **Safe writes**: `tagcore.save` tags a temp copy in the same folder, re-reads it, then `os.replace`. The UI backup option was removed at the user's request (`tagcore.backup()` still exists, unused by the UI).
   Before saving, `MainWindow._commit_pending_edits()` commits any open cell editor and offers to Apply side-panel edits — otherwise a late edit lands after the save and the row stays red.
3. **Preserve unrelated metadata**: only managed frames are rewritten. Serato GEOB frames, UFID, TXXX must survive byte-for-byte (tested). TBPM/TKEY are now *managed* fields (BPM/Key), rewritten with the same value unless edited. Keep the file's ID3 version (Serato writes v2.4); new tags get v2.3; call `update_to_v23()` before saving v2.3 so TDRC becomes TYER.
4. **Serato data: rename-only.** The only Serato write is renaming *existing* hot cues in `Serato Markers2` (the user asked for exactly this). Rules:
   - Only the name bytes of CUE entries change; LOOP/COLOR/BPMLOCK/unknown entries, the tail, other GEOB frames and `Serato Markers_` stay byte-identical.
   - Before writing, `_detect_style` must re-encode the *unchanged* data byte-for-byte; if not, renaming is refused (`SeratoWriteError`) and the UI disables it for that file.
   - Renames go through `tagcore.save` (temp copy → verify names → `os.replace`) and **always** back up the original to `.tagger-backup/`.
   - Names are cleaned (`clean_cue_name`: no control chars, ≤64 UTF-8 bytes).
   - Do not add cue moving/creating/colour edits without real Serato-exported fixtures.
   The Serato tab also edits standard ID3 fields (BPM, Key, Remixer, Grouping, Label). Format is reverse-engineered (community docs, e.g. Holzhaus/serato-tags); do not write it without real-file test fixtures.
5. **Original year**: earliest dated, official, non-compilation, non-DJ-mix release of the *matched recording*. Remixes/live versions are separate recordings → their own year. If not established, the year is `None` and shown as **"Unknown"** — never guess, never write "Unknown" to a file. iTunes dates are never used as the original year.
6. **Version safety**: a remix/extended/live/club mismatch caps the score at `mismatch_cap` (< medium threshold), so it is never auto-applied. Low-confidence ("manual") matches are only applied after the user picks one in *View Alternative Matches*.
7. **Row colours**: blue = loaded/nothing to save, red = unsaved changes, green = saved (`Track.status`). Editing a cell to its current value must not turn it red (`TrackModel.setData`).
9. **Targets**: batch actions (Lookup, Apply Metadata, Case Fix, Rename, Revert) act on *checked* rows if any are checked, otherwise on highlighted rows (`MainWindow.targets()`). Side-panel **Apply** buttons appear only when a field differs from what was loaded, and apply only the changed fields.
8. **MusicBrainz etiquette**: ≤1 req/s, meaningful User-Agent (`LookupConfig.user_agent` — set a real contact before release), honour 503/Retry-After. Cache everything (`~/Library/Caches/Tagger`).

## Field mapping (UI label → storage)
Title, Artist, Album, Album Artist, Year, Track Number, Genre, Comment, Remixer (TPE4 / ©… REMIXER / WM/ModifiedBy),
Grouping (TIT1 + GRP1 / ©grp / WM/ContentGroupDescription), Label (TPUB / LABEL / WM/Publisher),
BPM (TBPM / tmpo, integer / WM/BeatsPerMinute), Key (TKEY / ----:initialkey / WM/InitialKey),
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
- The user has run the app and tests on their Intel Mac. The DMG has not been built on a Mac by us yet: `build_dmg.sh` was only validated by a PyInstaller build + launch on Linux.
- Not verified on real Serato-exported files. Cue renaming is tested only on files built to the community-documented format; ask the user for a few real Serato files to add as fixtures. Serato may cache cue names in its own database: after renaming, the user may need to reload the track or use Serato's "Rescan ID3 Tags". Serato may prefer BPM from its own analysis data (GEOB `Serato Autotags`) over TBPM.
- Drag-and-drop between rename palettes and the pattern box isn't covered by automated tests (only double-click adds are).
- DMG is ad-hoc signed only: a downloaded copy needs right-click → Open the first time; a local build doesn't.
- Live MusicBrainz validation was limited by rate-limiting from the dev sandbox.
- Ideas: AcoustID fingerprinting (chromaprint) for files with no usable tags; write TDOR/TORY original-date frame; batch progress bar/cancel; Serato cue writing (needs real fixtures).
