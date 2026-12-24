"""Format-independent tag access built on mutagen (MP3/ID3, MP4/M4A, ASF/WMA)."""
from __future__ import annotations
import os, re, shutil, tempfile
import mutagen
from dataclasses import dataclass, field

from mutagen.id3 import (TBPM, TKEY, ID3, ID3NoHeaderError, TIT2, TPE1, TALB, TPE2, TDRC, TRCK,
                         TCON, COMM, TPE4, TIT1, GRP1, TPUB, POPM, APIC)
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.asf import ASF, ASFByteArrayAttribute

# Display order & labels used by the UI.
FIELDS = ["title", "artist", "album", "albumartist", "year", "tracknumber",
          "genre", "comment", "remixer", "grouping", "label", "bpm", "key", "rating"]
LABELS = {"title": "Title", "artist": "Artist", "album": "Album",
          "albumartist": "Album Artist", "year": "Year", "tracknumber": "Track Number",
          "genre": "Genre", "comment": "Comment", "remixer": "Remixer",
          "grouping": "Grouping", "label": "Label", "bpm": "BPM", "key": "Key", "rating": "Rating"}
SUPPORTED = (".mp3", ".m4a", ".mp4", ".aac", ".wma", ".asf")
POPM_EMAIL = "Windows Media Player 9 Series"  # what Windows/MusicBee/most tools use

# Rating is shown as 0-5 stars; each format stores it differently.
_STARS_TO_POPM = [0, 1, 64, 128, 196, 255]
def popm_to_stars(v: int) -> int:
    if v <= 0: return 0
    if v < 32: return 1
    if v < 96: return 2
    if v < 160: return 3
    if v < 224: return 4
    return 5
_STARS_TO_WMP = [0, 1, 25, 50, 75, 99]
def wmp_to_stars(v: int) -> int:
    return 0 if v <= 0 else (1 if v < 13 else 2 if v < 38 else 3 if v < 63 else 4 if v < 87 else 5)

def _stars(s: str) -> int:
    try: return max(0, min(5, int(float(s))))
    except (TypeError, ValueError): return 0

@dataclass
class Track:
    path: str
    tags: dict = field(default_factory=dict)       # current (possibly edited) values
    original: dict = field(default_factory=dict)   # values as last read / saved
    cover: bytes | None = None
    cover_mime: str = "image/jpeg"
    original_cover: bytes | None = None
    saved_once: bool = False
    duration: float | None = None
    ids: dict = field(default_factory=dict)       # {"isrc": ..., "mbid": ...} used for matching
    # online-lookup state (never written unless the user applies + saves)
    lookup: object = None                         # lookup.LookupResult
    proposal: dict | None = None                  # editable artist/title/album/year from the chosen match
    proposal_art: object = None                   # lookup.Artwork
    manual_choice: bool = False                   # user picked a candidate explicitly
    cue_renames: dict = field(default_factory=dict)  # {serato cue index: new name}, written on Save

    @property
    def dirty(self) -> bool:
        return self.tags != self.original or self.cover != self.original_cover or bool(self.cue_renames)

    @property
    def status(self) -> str:
        """'modified' (red) / 'saved' (green) / 'loaded' (blue)."""
        if self.dirty: return "modified"
        return "saved" if self.saved_once else "loaded"

    @property
    def ext(self): return os.path.splitext(self.path)[1].lower()

# ---------------------------------------------------------------- MP3 / ID3
_ID3_TEXT = {"title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2,
             "year": TDRC, "tracknumber": TRCK, "genre": TCON, "remixer": TPE4,
             "label": TPUB, "bpm": TBPM, "key": TKEY}

def _read_id3(path):
    out = {k: "" for k in FIELDS}; cover = None; mime = "image/jpeg"
    try: id3 = ID3(path)
    except ID3NoHeaderError: return out, None, mime
    for k, cls in _ID3_TEXT.items():
        fr = id3.get(cls.__name__)
        if fr and fr.text: out[k] = str(fr.text[0])
    out["year"] = out["year"][:4]
    # Grouping: iTunes >=12.5 writes GRP1, everyone else uses TIT1.
    for fid in ("GRP1", "TIT1"):
        fr = id3.get(fid)
        if fr and fr.text: out["grouping"] = str(fr.text[0]); break
    comms = id3.getall("COMM")
    if comms:
        c = next((c for c in comms if c.desc == ""), comms[0])
        out["comment"] = str(c.text[0]) if c.text else ""
    popms = id3.getall("POPM")
    if popms:
        p = next((p for p in popms if p.email == POPM_EMAIL), popms[0])
        out["rating"] = str(popm_to_stars(p.rating)) if p.rating else ""
    pics = id3.getall("APIC")
    if pics:
        p = next((p for p in pics if p.type == 3), pics[0]); cover, mime = p.data, p.mime
    return out, cover, mime

def _write_id3(path, tags, cover, mime):
    tags = dict(tags)
    if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", tags.get("year", "") or ""): tags["year"] = ""
    try: id3 = ID3(path)
    except ID3NoHeaderError: id3 = ID3()
    for k, cls in _ID3_TEXT.items():
        id3.delall(cls.__name__)
        if tags.get(k): id3.add(cls(encoding=3, text=[tags[k]]))
    id3.delall("TIT1"); id3.delall("GRP1")
    if tags.get("grouping"):
        id3.add(TIT1(encoding=3, text=[tags["grouping"]]))
        id3.add(GRP1(encoding=3, text=[tags["grouping"]]))
    id3.delall("COMM::XXX"); id3.delall("COMM::eng")
    for c in [c for c in id3.getall("COMM") if c.desc == ""]: id3.delall(c.HashKey)
    if tags.get("comment"):
        id3.add(COMM(encoding=3, lang="eng", desc="", text=[tags["comment"]]))
    id3.delall("POPM:" + POPM_EMAIL)
    s = _stars(tags.get("rating"))
    if s:
        id3.add(POPM(email=POPM_EMAIL, rating=_STARS_TO_POPM[s], count=0))
    id3.delall("APIC")
    if cover:
        id3.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover))
    # Keep the file's existing ID3 version (Serato writes v2.4); new tags get v2.3 for compatibility.
    # TDRC is written as TDRC in v2.4 and converted to TYER by mutagen for v2.3.
    # Frames we don't manage (GEOB Serato data, TBPM, TKEY, UFID, TXXX ...) are left untouched.
    ver = 4 if getattr(id3, "version", (2, 3, 0))[1] == 4 and id3.size else 3
    if ver == 3: id3.update_to_v23()          # TDRC -> TYER (+TDAT), drops v2.4-only frames mutagen can't map
    id3.save(path, v2_version=ver, v1=1)

# ---------------------------------------------------------------- MP4 / M4A
_FF = "----:com.apple.iTunes:"
_MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART",
        "year": "\xa9day", "genre": "\xa9gen", "comment": "\xa9cmt", "grouping": "\xa9grp"}
_MP4_FF = {"remixer": _FF + "REMIXER", "label": _FF + "LABEL", "rating": _FF + "RATING", "key": _FF + "initialkey"}

def _read_mp4(path):
    out = {k: "" for k in FIELDS}; m = MP4(path); t = m.tags or {}
    for k, a in _MP4.items():
        if a in t and t[a]: out[k] = str(t[a][0])
    out["year"] = out["year"][:4]
    for k, a in _MP4_FF.items():
        if a in t and t[a]: out[k] = bytes(t[a][0]).decode("utf-8", "replace")
    if "tmpo" in t and t["tmpo"]: out["bpm"] = str(t["tmpo"][0])
    if "trkn" in t and t["trkn"]:
        n, tot = t["trkn"][0]; out["tracknumber"] = f"{n}/{tot}" if tot else (str(n) if n else "")
    cover = mime = None
    if "covr" in t and t["covr"]:
        c = t["covr"][0]; cover = bytes(c)
        mime = "image/png" if c.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"
    return out, cover, mime or "image/jpeg"

def _parse_track(s):
    m = re.match(r"\s*(\d+)\s*(?:/\s*(\d+))?", s or "")
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None

def _write_mp4(path, tags, cover, mime):
    m = MP4(path)
    if m.tags is None: m.add_tags()
    t = m.tags
    for k, a in _MP4.items():
        t.pop(a, None)
        if tags.get(k): t[a] = [tags[k]]
    for k, a in _MP4_FF.items():
        t.pop(a, None)
        v = str(_stars(tags[k]) or "") if k == "rating" else tags.get(k)
        if v: t[a] = [MP4FreeForm(v.encode("utf-8"))]
    t.pop("tmpo", None)
    try:
        if tags.get("bpm"): t["tmpo"] = [int(round(float(tags["bpm"])))]   # MP4 stores whole-number BPM
    except ValueError: pass
    t.pop("trkn", None)
    tr = _parse_track(tags.get("tracknumber"))
    if tr: t["trkn"] = [tr]
    t.pop("covr", None)
    if cover:
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        t["covr"] = [MP4Cover(cover, imageformat=fmt)]
    m.save()

# ---------------------------------------------------------------- ASF / WMA
_ASF = {"title": "Title", "artist": "Author", "album": "WM/AlbumTitle",
        "albumartist": "WM/AlbumArtist", "year": "WM/Year", "tracknumber": "WM/TrackNumber",
        "genre": "WM/Genre", "comment": "Description", "remixer": "WM/ModifiedBy",
        "grouping": "WM/ContentGroupDescription", "label": "WM/Publisher",
        "bpm": "WM/BeatsPerMinute", "key": "WM/InitialKey"}

def _asf_pic_parse(b):
    import struct
    i = 5  # type(1) + size(4)
    def wstr(i):
        j = i
        while b[j:j+2] != b"\0\0": j += 2
        return b[i:j].decode("utf-16-le"), j + 2
    mime, i = wstr(i); _, i = wstr(i)
    return mime, b[i:]

def _asf_pic_build(data, mime):
    import struct
    return (struct.pack("<bi", 3, len(data)) + mime.encode("utf-16-le") + b"\0\0"
            + "Cover".encode("utf-16-le") + b"\0\0" + data)

def _read_asf(path):
    out = {k: "" for k in FIELDS}; a = ASF(path); t = a.tags
    for k, n in _ASF.items():
        if n in t and t[n]: out[k] = str(t[n][0].value)
    if "WM/SharedUserRating" in t and t["WM/SharedUserRating"]:
        s = wmp_to_stars(int(t["WM/SharedUserRating"][0].value)); out["rating"] = str(s) if s else ""
    cover = None; mime = "image/jpeg"
    if "WM/Picture" in t and t["WM/Picture"]:
        mime, cover = _asf_pic_parse(t["WM/Picture"][0].value)
    return out, cover, mime

def _write_asf(path, tags, cover, mime):
    from mutagen.asf import ASFDWordAttribute
    a = ASF(path); t = a.tags
    for k, n in _ASF.items():
        if n in t: del t[n]
        if tags.get(k): t[n] = [tags[k]]
    if "WM/SharedUserRating" in t: del t["WM/SharedUserRating"]
    s = _stars(tags.get("rating"))
    if s: t["WM/SharedUserRating"] = [ASFDWordAttribute(_STARS_TO_WMP[s])]
    if "WM/Picture" in t: del t["WM/Picture"]
    if cover: t["WM/Picture"] = [ASFByteArrayAttribute(_asf_pic_build(cover, mime))]
    a.save()

# ---------------------------------------------------------------- public API
def _handlers(ext):
    if ext == ".mp3": return _read_id3, _write_id3
    if ext in (".m4a", ".mp4", ".aac"): return _read_mp4, _write_mp4
    if ext in (".wma", ".asf"): return _read_asf, _write_asf
    raise ValueError(f"Unsupported format: {ext}")

def _info(path):
    duration, ids = None, {}
    try:
        f = mutagen.File(path)
        if f is not None and f.info: duration = float(f.info.length)
        if path.lower().endswith(".mp3"):
            id3 = ID3(path)
            if id3.getall("TSRC"): ids["isrc"] = str(id3.getall("TSRC")[0].text[0])
            for u in id3.getall("UFID"):
                if u.owner == "http://musicbrainz.org": ids["mbid"] = u.data.decode("ascii", "ignore")
    except Exception:
        pass
    return duration, ids

def fmt_bpm(v: str) -> str:
    """At most 2 decimals: "64.500000" -> "64.5". Anything that isn't a number is left alone."""
    try: return f"{float(v):.2f}".rstrip("0").rstrip(".")
    except ValueError: return v

def load(path) -> Track:
    r, _ = _handlers(os.path.splitext(path)[1].lower())
    tags, cover, mime = r(path)
    if tags.get("bpm"): tags["bpm"] = fmt_bpm(tags["bpm"])
    t = Track(path, dict(tags), dict(tags), cover, mime, cover)
    t.duration, t.ids = _info(path)
    return t

BACKUP_DIR = ".tagger-backup"
def backup(path) -> str:
    """Copy the untouched original to <folder>/.tagger-backup/<name>.<timestamp>.bak"""
    import time
    d = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR); os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, f"{os.path.basename(path)}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
    shutil.copy2(path, dst); return dst

def save(track: Track, make_backup: bool = False):
    """Safe write: tag a temp copy in the same folder, verify, then atomically replace.
    Only called on an explicit user Save. make_backup keeps a copy of the original first."""
    _, w = _handlers(track.ext)
    if track.tags.get("bpm"): track.tags["bpm"] = fmt_bpm(track.tags["bpm"])
    if track.cue_renames and track.ext != ".mp3": raise ValueError("cue renaming is only supported for MP3")
    if make_backup or track.cue_renames: backup(track.path)   # Serato edits always keep the original
    d = os.path.dirname(os.path.abspath(track.path))
    fd, tmp = tempfile.mkstemp(prefix=".tagtmp-", suffix=track.ext, dir=d); os.close(fd)
    try:
        shutil.copy2(track.path, tmp)
        w(tmp, track.tags, track.cover, track.cover_mime)
        if track.cue_renames:
            import serato
            serato.apply_cue_renames(tmp, track.cue_renames)   # only the Markers2 cue names change
        _handlers(track.ext)[0](tmp)            # re-read to verify the file is still valid
        os.replace(tmp, track.path)
    except BaseException:
        if os.path.exists(tmp): os.unlink(tmp)
        raise
    fresh = load(track.path)
    track.tags, track.original = dict(fresh.tags), dict(fresh.tags)
    track.cover = track.original_cover = fresh.cover
    track.cue_renames = {}
    track.saved_once = True

def scan(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                for f in sorted(files):
                    if f.lower().endswith(SUPPORTED) and not f.startswith("."):
                        yield os.path.join(root, f)
        elif p.lower().endswith(SUPPORTED):
            yield p

_BAD = re.compile(r'[/\\:*?"<>|\x00-\x1f]')
def format_name(track: Track, pattern: str) -> str:
    def sub(m):
        k = m.group(1).lower().replace(" ", "")
        v = track.tags.get(k, "")
        if k == "tracknumber": v = (_parse_track(v) or (0,))[0]; v = f"{v:02d}" if v else ""
        return _BAD.sub("_", str(v)).strip()
    name = re.sub(r"%([A-Za-z ]+)%", sub, pattern).strip(" .") or "untitled"
    return name + track.ext

def rename(track: Track, pattern: str) -> str:
    new = os.path.join(os.path.dirname(track.path), format_name(track, pattern))
    if os.path.abspath(new) == os.path.abspath(track.path): return new
    base, ext = os.path.splitext(new); i = 2
    while os.path.exists(new): new = f"{base} ({i}){ext}"; i += 1
    os.rename(track.path, new); track.path = new
    return new
