"""String normalisation, title/version parsing, filename parsing and similarity."""
from __future__ import annotations
import os, re, unicodedata
from difflib import SequenceMatcher
from .models import Version, Query

def strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).replace("ø", "o").replace("ß", "ss")

def norm(s: str) -> str:
    s = strip_accents(s or "").lower()
    s = s.replace("&", " and ").replace("+", " and ")
    s = re.sub(r"[’'\.]", "", s)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"^the\s+", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()

FEAT_RE = re.compile(r"\b(?:feat|ft|featuring|with)\b\.?\s+(.+)$", re.I)
ARTIST_SPLIT = re.compile(r"\s*(?:,|;|/|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b|\bvs\b\.?|\bx\b|&|\band\b|\bwith\b)\s*", re.I)

def split_artists(s: str) -> list[str]:
    return [norm(p) for p in ARTIST_SPLIT.split(s or "") if norm(p)]

_FIXED = [  # (regex on lowercase group text, kind)
    (r"\bradio (?:edit|mix|version)\b|\bsingle (?:version|edit)\b|^edit$|\bshort (?:edit|version)\b", "radio"),
    (r"\bextended\b", "extended"),
    (r"\bclub (?:mix|version)\b", "club"),
    (r"\boriginal (?:mix|version)\b|\balbum version\b", "original"),
    (r"\b(?:dub|dub mix)$", "dub"),
    (r"\binstrumental\b", "instrumental"),
    (r"\bacoustic\b|\bunplugged\b", "acoustic"),
    (r"\blive\b", "live"),
    (r"\bdemo\b", "demo"),
    (r"\bremaster(?:ed)?\b|\b\d{4} (?:digital )?remaster", "remaster"),
]
_REMIX = re.compile(r"^(.*?)\s*\b(remix|rmx|re-?mix|rework|re-?edit|bootleg|vip|refix|edit|mix|version)\b", re.I)
_NOT_REMIXER = {"", "radio", "extended", "club", "original", "album", "single", "dub", "short", "the", "12", "7", "12 inch", "7 inch", "mono", "stereo"}
_PRIORITY = ["remix", "live", "extended", "club", "dub", "instrumental", "acoustic", "demo", "radio", "original", "remaster"]
JUNK = re.compile(r"\b(official (?:music )?video|official audio|lyric(?:s)? video|lyrics|hq|hd|4k|audio|free download|clip officiel)\b", re.I)

def classify_group(g: str) -> Version | None:
    low = norm(g)
    if not low: return None
    for rx, kind in _FIXED:
        if re.search(rx, low): return Version(kind, "", g)
    m = _REMIX.match(low)
    if m:
        who = m.group(1).strip()
        if m.group(2) in ("mix", "version", "edit") and who in _NOT_REMIXER: return None
        if who not in _NOT_REMIXER: return Version("remix", who, g)
        return Version("remix", "", g)
    return None

def parse_title(title: str):
    """-> (base_title, Version, featured_artists). Recognises (...) [...] and ' - suffix' groups."""
    t = title or ""; featured, found = [], []
    groups = re.findall(r"[\(\[]([^\)\]]*)[\)\]]", t)
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", t)
    m = re.search(r"\s[-–—]\s(.+)$", t)
    if m and (classify_group(m.group(1)) or JUNK.search(m.group(1))):
        groups.append(m.group(1)); t = t[:m.start()]
    fm = FEAT_RE.search(t)
    if fm and re.search(r"\s(?:feat|ft|featuring)\b", t, re.I):
        featured += split_artists(fm.group(1)); t = t[:fm.start()]
    for g in groups:
        f2 = FEAT_RE.match(g.strip())
        if f2: featured += split_artists(f2.group(1)); continue
        v = classify_group(g)
        if v: found.append(v)
    version = Version()
    if found: version = min(found, key=lambda v: _PRIORITY.index(v.kind))
    base = re.sub(r"\s+", " ", t).strip(" -–—")
    return base or (title or "").strip(), version, featured

def parse_filename(path: str):
    """-> (artist, title) from common DJ / download file naming patterns."""
    s = os.path.splitext(os.path.basename(path or ""))[0]
    s = s.replace("_", " ")
    s = re.sub(r"\[(?:www\.|https?:)[^\]]*\]|\((?:www\.|https?:)[^\)]*\)", " ", s, flags=re.I)
    s = re.sub(r"[\(\[]\s*(?:%s)\s*[\)\]]" % JUNK.pattern, " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:\d{1,3}|[A-Da-d]\d)\s*[-.)]\s*", "", s)              # "01 - ", "01. ", "A1) "
    s = re.sub(r"^\d{2}\s+(?=.+\s[-–—]\s)", "", s)                         # "01 Artist - Title"
    parts = re.split(r"\s+[-–—]\s+", s)
    if len(parts) >= 2:
        # "Artist - Title - Extended Mix" -> keep the suffix with the title
        return parts[0].strip(), " - ".join(parts[1:]).strip()
    m = re.match(r"^(.+?)\s*-\s*(.+)$", s)                                  # "Artist-Title"
    if m and not re.search(r"\d-\d", s): return m.group(1).strip(), m.group(2).strip()
    return "", s

def _tokens(s): return set(s.split())

def sim(a: str, b: str) -> float:
    if not a or not b: return 0.0
    if a == b: return 1.0
    ta, tb = _tokens(a), _tokens(b)
    tok = 2 * len(ta & tb) / (len(ta) + len(tb)) if ta and tb else 0.0
    return max(SequenceMatcher(None, a, b).ratio(), tok)

def title_sim(a: str, b: str) -> float: return sim(norm(a), norm(b))

def artist_sim(a: str, b: str) -> float:
    full = sim(norm(a), norm(b))
    pa, pb = split_artists(a), split_artists(b)
    if not pa or not pb: return full
    first = max(sim(pa[0], x) for x in pb)       # main artist of the file must appear in the candidate
    overlap = sum(max(sim(x, y) for y in pb) for x in pa) / len(pa)
    return max(full, 0.6 * first + 0.4 * overlap)

JUNK_TITLE = re.compile(r"^(track\s*\d+|unknown|untitled|audio\s*track(?:\s*\d+)?|\d+|new recording.*)$", re.I)

def build_query(tags: dict, path: str = "", duration=None, ids: dict | None = None) -> Query:
    ids = ids or {}
    artist = (tags.get("artist") or "").strip(); title = (tags.get("title") or "").strip()
    from_fn = False
    if not artist and " - " in title: artist, title = [x.strip() for x in title.split(" - ", 1)]
    if (not title or JUNK_TITLE.match(title) or artist.lower() in ("", "unknown artist", "various artists")) and path:
        fa, ft = parse_filename(path)
        if not title or JUNK_TITLE.match(title): title, from_fn = ft, True
        if artist.lower() in ("", "unknown artist", "various artists") and fa: artist, from_fn = fa, True
    base, ver, feat = parse_title(title)
    _, aver, afeat = parse_title(artist)       # "Artist feat. X" in the artist field
    artist_main = re.split(r"\s(?:feat|ft|featuring)\b\.?", artist, flags=re.I)[0].strip() or artist
    remixer = (tags.get("remixer") or "").strip()
    if ver.kind in ("unknown", "original") and remixer:
        ver = Version("remix", norm(remixer), f"{remixer} Remix")
    elif ver.kind == "remix" and not ver.remixer and remixer:
        ver.remixer = norm(remixer)
    return Query(artist=artist_main, title=title, album=(tags.get("album") or "").strip(),
                 duration=duration, isrc=(ids.get("isrc") or "").strip().upper(),
                 mbid=(ids.get("mbid") or "").strip(), version=ver, base_title=base,
                 featured=feat + afeat, from_filename=from_fn)
