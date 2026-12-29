"""Read-only parser for Serato DJ data stored in MP3 ID3 tags.

Serato keeps its per-track data in ID3 GEOB frames:
  * "Serato Markers2"  - current format (Serato DJ): hot cues, saved loops, track colour, BPM lock
  * "Serato Markers_"  - legacy format (Scratch Live / early DJ), still present in many files
  * "Serato BeatGrid", "Serato Autotags", "Serato Overview", "Serato Analysis" - not parsed here
Standard frames Serato uses for its library columns: TIT1 = Grouping, TPE4 = Remixer,
TPUB = Label, TBPM = BPM, TKEY = Key, COMM = Comment.

The binary layouts follow the community reverse-engineering documentation
(e.g. github.com/Holzhaus/serato-tags). Serato does not publish an official spec,
so everything here is parsed defensively and read-only: we never rewrite these frames,
and tag saves leave them byte-for-byte untouched.
"""
from __future__ import annotations
import base64, struct
from dataclasses import dataclass, field
from mutagen.id3 import GEOB, ID3NoHeaderError
from mutagen.id3 import ID3, ID3NoHeaderError

@dataclass
class Cue:
    index: int            # 0-based slot (Serato shows slot index+1)
    position_ms: int
    color: str            # "#rrggbb"
    name: str = ""
    @property
    def time(self) -> str: return fmt_ms(self.position_ms)

@dataclass
class Loop:
    index: int
    start_ms: int
    end_ms: int
    name: str = ""
    locked: bool = False
    color: str = ""

@dataclass
class SeratoData:
    cues: list = field(default_factory=list)
    loops: list = field(default_factory=list)
    track_color: str = ""
    bpm_lock: bool | None = None
    bpm: str = ""
    key: str = ""
    grouping: str = ""
    remixer: str = ""
    label: str = ""
    source: str = ""          # which GEOB frame the cues came from
    frames: list = field(default_factory=list)   # names of Serato GEOB frames present
    warnings: list = field(default_factory=list)
    @property
    def has_serato(self): return bool(self.frames)

def fmt_ms(ms: int) -> str:
    m, s = divmod(ms / 1000.0, 60)
    return f"{int(m):02d}:{s:06.3f}"

def _rgb(b: bytes) -> str: return "#" + b.hex()

def _cstr(buf: bytes, i: int):
    j = buf.index(b"\x00", i)
    return buf[i:j].decode("utf-8", "replace"), j + 1

# ---------------------------------------------------------------- Markers2
def _b64(payload: bytes) -> bytes:
    data = payload.split(b"\x00", 1)[0]                      # zero padding follows the text
    data = b"".join(data.split())                            # strip embedded newlines
    for extra in (b"", b"=", b"==", b"A==", b"A="):          # Serato omits padding / adds a stray char
        try: return base64.b64decode(data + extra, validate=False)
        except Exception: pass
    try: return base64.b64decode(data[:len(data) - len(data) % 4])
    except Exception: return b""

def parse_markers2(data: bytes, out: SeratoData):
    if len(data) < 2 or data[:2] != b"\x01\x01":
        out.warnings.append("Markers2: unknown header"); return
    raw = _b64(data[2:])
    if raw[:2] != b"\x01\x01":
        out.warnings.append("Markers2: could not decode payload"); return
    i = 2
    while i < len(raw) and raw[i] != 0:
        try:
            name, i = _cstr(raw, i)
            (ln,) = struct.unpack(">I", raw[i:i+4]); i += 4
            body = raw[i:i+ln]; i += ln
        except (ValueError, struct.error):
            out.warnings.append("Markers2: truncated entry"); break
        try:
            if name == "CUE":
                idx, pos = body[1], struct.unpack(">I", body[2:6])[0]
                cname, _ = _cstr(body, 12) if len(body) > 12 else ("", 0)
                out.cues.append(Cue(idx, pos, _rgb(body[7:10]), cname))
            elif name == "LOOP":
                idx = body[1]; st, en = struct.unpack(">II", body[2:10])
                locked = bool(body[19]) if len(body) > 19 else False
                lname, _ = _cstr(body, 20) if len(body) > 20 else ("", 0)
                out.loops.append(Loop(idx, st, en, lname, locked, _rgb(body[15:18]) if len(body) > 18 else ""))
            elif name == "COLOR":
                out.track_color = _rgb(body[1:4])
            elif name == "BPMLOCK":
                out.bpm_lock = bool(body[0])
        except (IndexError, ValueError, struct.error):
            out.warnings.append(f"Markers2: malformed {name} entry")
    out.source = "Serato Markers2"

# ---------------------------------------------------------------- legacy Markers_
def _u7(b: bytes) -> int:
    """Serato 'Markers_' packs 32-bit values into 4 bytes of 7 bits each (MIDI-style)."""
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)

def _u7_color(b: bytes) -> str:
    v = _u7(b); return "#%06x" % (v & 0xFFFFFF)

def parse_markers_legacy(data: bytes, out: SeratoData):
    if data[:2] != b"\x02\x05" or len(data) < 6: return
    (count,) = struct.unpack(">I", data[2:6])
    cues, loops, i = [], [], 6
    for n in range(count):
        e = data[i:i+22]; i += 22
        if len(e) < 22: break
        # layout: start_set(1) start(4) end_set(1) end(4) unknown(6) color(4) type(1) locked(1)
        start_set, end_set, kind = e[0] != 0x7F, e[5] != 0x7F, e[20]
        if not start_set or kind == 0: continue
        start = _u7(e[1:5]); color = _u7_color(e[16:20])
        if kind == 1:   cues.append(Cue(n, start, color))
        elif kind == 3: loops.append(Loop(n - 5, start, _u7(e[6:10]) if end_set else start, "", bool(e[21]), color))
    if i + 4 <= len(data) and not out.track_color: out.track_color = _u7_color(data[i:i+4])
    if not out.cues and cues: out.cues, out.source = cues, "Serato Markers_"
    if not out.loops and loops: out.loops = loops

# ---------------------------------------------------------------- public
def read(path: str) -> SeratoData:
    out = SeratoData()
    try: id3 = ID3(path)
    except ID3NoHeaderError: return out
    except Exception as e: out.warnings.append(str(e)); return out
    geobs = {g.desc: g.data for g in id3.getall("GEOB") if g.desc.startswith("Serato")}
    out.frames = sorted(geobs)
    if "Serato Markers2" in geobs: parse_markers2(geobs["Serato Markers2"], out)
    if "Serato Markers_" in geobs: parse_markers_legacy(geobs["Serato Markers_"], out)
    out.cues.sort(key=lambda c: c.index); out.loops.sort(key=lambda l: l.index)
    def txt(fid):
        f = id3.get(fid); return str(f.text[0]) if f and f.text else ""
    out.bpm, out.key = txt("TBPM"), txt("TKEY")
    out.grouping, out.remixer, out.label = txt("TIT1"), txt("TPE4"), txt("TPUB")
    return out

# ---------------------------------------------------------------- test helper
def build_markers2(cues=(), loops=(), color="ff0000", bpm_lock=False) -> bytes:
    """Encode a Markers2 payload (used by the test-suite to fabricate Serato files)."""
    def entry(name, body): return name.encode() + b"\x00" + struct.pack(">I", len(body)) + body
    raw = b"\x01\x01" + entry("COLOR", b"\x00" + bytes.fromhex(color))
    for idx, ms, rgb, name in cues:
        raw += entry("CUE", b"\x00" + bytes([idx]) + struct.pack(">I", ms) + b"\x00" + bytes.fromhex(rgb) + b"\x00\x00" + name.encode() + b"\x00")
    for idx, st, en, name in loops:
        raw += entry("LOOP", b"\x00" + bytes([idx]) + struct.pack(">II", st, en) + b"\xff\xff\xff\xff" + b"\x00\x27\xaa\xe1" + b"\x00" + b"\x00" + name.encode() + b"\x00")
    raw += entry("BPMLOCK", bytes([1 if bpm_lock else 0])) + b"\x00"
    enc = base64.b64encode(raw).rstrip(b"=")
    enc = b"\n".join(enc[i:i+72] for i in range(0, len(enc), 72))
    return (b"\x01\x01" + enc).ljust(470, b"\x00")


# ================================================================ cue renaming (write support)
# Deliberately narrow: only the *name* of existing CUE entries in "Serato Markers2" can change.
# Every other entry (LOOP, COLOR, BPMLOCK, unknown types) and every other byte is preserved.
class SeratoWriteError(Exception): pass

MAX_CUE_NAME = 64

def _m2_split(data: bytes):
    """-> (entries [(name, body)], tail_after_terminator, raw) or raise SeratoWriteError."""
    if len(data) < 2 or data[:2] != b"\x01\x01": raise SeratoWriteError("unknown Markers2 header")
    raw = _b64(data[2:])
    if raw[:2] != b"\x01\x01": raise SeratoWriteError("could not decode Markers2 payload")
    i, entries = 2, []
    while i < len(raw) and raw[i] != 0:
        try:
            name, i = _cstr(raw, i)
            (ln,) = struct.unpack(">I", raw[i:i+4]); i += 4
        except (ValueError, struct.error): raise SeratoWriteError("truncated Markers2 entry")
        body = raw[i:i+ln]
        if len(body) != ln: raise SeratoWriteError("truncated Markers2 entry")
        entries.append((name, body)); i += ln
    return entries, raw[i:], raw

def _m2_join(entries, tail):
    return b"\x01\x01" + b"".join(n.encode("ascii") + b"\x00" + struct.pack(">I", len(b)) + b for n, b in entries) + tail

def _encode(raw: bytes, style: dict, min_len: int) -> bytes:
    enc = base64.b64encode(raw)
    if not style["padding"]: enc = enc.rstrip(b"=")
    enc += style["suffix"]
    if style["line"]: enc = b"\n".join(enc[i:i + style["line"]] for i in range(0, len(enc), style["line"]))
    out = b"\x01\x01" + enc
    return out.ljust(min_len, b"\x00") if len(out) < min_len else out + style["after"]

def _detect_style(data: bytes, raw: bytes):
    """Find the encoding variant that reproduces the ORIGINAL frame byte-for-byte, or None."""
    text = data[2:].split(b"\x00", 1)[0]
    lines = text.split(b"\n")
    line = len(lines[0]) if len(lines) > 1 else 0
    for padding in (False, True):
        for suffix in (b"", b"A"):
            for after in (b"", b"\x00"):
                st = {"line": line, "padding": padding, "suffix": suffix, "after": after}
                if _encode(raw, st, len(data)) == data: return st
    return None

def rename_cues_payload(data: bytes, names: dict) -> bytes:
    """Return a new Markers2 payload with cue names replaced. names: {cue_index: new_name}."""
    entries, tail, raw = _m2_split(data)
    style = _detect_style(data, raw)
    if style is None:
        raise SeratoWriteError("this file's Serato data uses an encoding the app can't reproduce exactly, "
                               "so renaming is disabled to protect your cue points")
    color = names.get("color"); names = {k: v for k, v in names.items() if k != "color"}
    found = set(); out = []
    if color:
        if not any(n == "COLOR" for n, _ in entries): entries = [("COLOR", b"\x00" + bytes.fromhex(color))] + list(entries)
        entries = [(n, b[:1] + bytes.fromhex(color) + b[4:] if n == "COLOR" else b) for n, b in entries]
    for name, body in entries:
        if name == "CUE" and len(body) >= 13 and body[1] in names:
            j = body.index(b"\x00", 12) if b"\x00" in body[12:] else len(body)
            new = clean_cue_name(names[body[1]]).encode("utf-8")
            body = body[:12] + new + b"\x00" + body[j + 1:]
            found.add(body[1])
        out.append((name, body))
    missing = set(names) - found
    if missing: raise SeratoWriteError(f"cue slot(s) {sorted(i + 1 for i in missing)} not found")
    new_raw = _m2_join(out, tail)
    # keep the original frame size (Serato zero-pads) when the new data fits
    return _encode(new_raw, style, len(data))

def clean_cue_name(s: str) -> str:
    s = "".join(c for c in (s or "") if c >= " " and c != "\x7f").strip()
    while len(s.encode("utf-8")) > MAX_CUE_NAME: s = s[:-1]
    return s

def can_rename(path: str):
    """-> (True, "") or (False, reason). Checks the round-trip guarantee without writing anything."""
    try: id3 = ID3(path)
    except Exception as e: return False, f"no ID3 tag ({e})"
    g = [x for x in id3.getall("GEOB") if x.desc == "Serato Markers2"]
    if not g: return False, "no Serato Markers2 data (cues created by Serato DJ are needed)"
    try:
        entries, tail, raw = _m2_split(g[0].data)
        if _detect_style(g[0].data, raw) is None:
            return False, "Serato data encoding could not be reproduced exactly – renaming disabled for safety"
    except SeratoWriteError as e: return False, str(e)
    return True, ""

def can_set_color(path: str):
    """Colour can also be added to a file that has no Serato cue data at all."""
    ok, why = can_rename(path)
    if ok: return ok, why
    try: id3 = ID3(path)
    except ID3NoHeaderError: return True, ""
    except Exception as e: return False, f"unreadable tag ({e})"
    if any(x.desc in ("Serato Markers2", "Serato Markers_") for x in id3.getall("GEOB")): return False, why
    return True, ""

def _legacy_color(data: bytes, color: str) -> bytes:
    """Set the track colour footer of the legacy 'Markers_' frame (four 7-bit bytes)."""
    i = 6 + int.from_bytes(data[2:6], "big") * 22
    if i + 4 > len(data): return data
    v = int(color, 16)
    return data[:i] + bytes((v >> s) & 0x7F for s in (21, 14, 7, 0)) + data[i + 4:]

def apply_cue_renames(path: str, names: dict):
    """Rewrite only the Markers2 GEOB in an MP3 (used on the temp copy during a safe save)."""
    if not names: return
    try: id3 = ID3(path)
    except ID3NoHeaderError: id3 = ID3()
    frames = [x for x in id3.getall("GEOB") if x.desc == "Serato Markers2"]
    if not frames and set(names) == {"color"} and can_set_color(path)[0]:
        id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2",
                     data=build_markers2(color=names["color"])))
        frames = [x for x in id3.getall("GEOB") if x.desc == "Serato Markers2"]
    if not frames: raise SeratoWriteError("no Serato Markers2 data")
    frames[0].data = rename_cues_payload(frames[0].data, names)
    color = names.get("color")
    if color:
        for x in id3.getall("GEOB"):
            if x.desc == "Serato Markers_": x.data = _legacy_color(x.data, color)
    ver = 4 if id3.version[1] == 4 else 3
    if ver == 3: id3.update_to_v23()
    id3.save(path, v2_version=ver, v1=1)
    got = {c.index: c.name for c in read(path).cues}
    if color and read(path).track_color.lower() != "#" + color.lower(): raise SeratoWriteError("verification failed for track colour")
    for i, n in names.items():
        if i == "color": continue
        if got.get(i) != clean_cue_name(n): raise SeratoWriteError(f"verification failed for cue {i + 1}")
