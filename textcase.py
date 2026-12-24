"""Case fixing for tag text: Title Case (smart) and ALL CAPS."""
import re

# Always kept upper-case (DJ culture / common acronyms / roman numerals)
ACRONYMS = {"DJ", "MC", "UK", "US", "USA", "EP", "LP", "VIP", "RMX", "ID", "TV", "NYC", "LA", "DNB", "R&B",
            "OK", "BPM", "UKG", "EDM", "CD", "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
            "ABBA", "AC/DC", "INXS", "KLF", "MGMT", "UB40", "NWA", "TLC", "EMF", "OMD", "REM", "UFO"}
# Kept lower-case (credits)
LOWER = {"featuring", "vs.", "vs", "x"}
FEATURE = {"ft", "ft.", "feat", "feat."}          # always written "Ft"
_INITIALS = re.compile(r"(?:[^\W\d_]\.)+[^\W\d_]?(?:'[sS])?[,;:!?]*")   # T.I, B.o.B, R.I.P.
_TOKEN = re.compile(r"(\s+|[-/(\[\]){}])")

def _word(w: str, first: bool) -> str:
    if not w or not any(c.isalpha() for c in w): return w
    if w.lower() in FEATURE: return "Ft"
    if _INITIALS.fullmatch(w):                           # T.i -> T.I, but keep a possessive 's
        head, mark, tail = w.partition("'")
        return head.upper() + mark + tail.lower()
    up = w.upper()
    if up in ACRONYMS or up.rstrip(".") in ACRONYMS: return up
    if w.lower() in LOWER and not first: return w.lower()
    letters = [c for c in w if c.isalpha()]
    mixed = any(c.isupper() for c in letters[1:]) and any(c.islower() for c in letters)
    if mixed: return w                                   # McCartney, DeLorean, iPhone-style names
    i = next(i for i, c in enumerate(w) if c.isalpha())
    if i > 0 and w[:i].isdigit(): return w.lower()       # 2nd, 90s, 4am
    return w[:i] + w[i].upper() + w[i + 1:].lower()      # Don't, 'Til, (Remix

def title_case(s: str) -> str:
    if not s: return s
    s = re.sub(r"(?i)\b(?:ft|feat)\.(?=\w)", "Ft ", s)    # "ft.Drake" -> "Ft Drake"
    out = []; first = True
    for word in re.split(r"(\s+)", s):
        if not word or word.isspace(): out.append(word); continue
        core = word.strip("()[]{}")
        if core.upper() in ACRONYMS:                      # whole-word acronyms incl. AC/DC, R&B
            out.append(word.replace(core, core.upper())); first = False; continue
        for p in _TOKEN.split(word):
            if not p or _TOKEN.fullmatch(p): out.append(p); continue
            out.append(_word(p, first)); first = False
    return "".join(out)

def all_caps(s: str) -> str:
    return (s or "").upper()

MODES = {"title": title_case, "caps": all_caps}
DEFAULT_FIELDS = ["title", "artist", "album", "albumartist", "remixer"]
CASE_FIELDS = ["title", "artist", "album", "albumartist", "remixer", "grouping", "label", "genre", "comment"]

def fix_tracks(tracks, mode="title", fields=DEFAULT_FIELDS) -> int:
    """Apply in memory (rows turn red; nothing is written until Save). Returns number of changed tracks."""
    fn = MODES[mode]; changed = 0
    for t in tracks:
        before = dict(t.tags)
        for f in fields:
            if t.tags.get(f): t.tags[f] = fn(t.tags[f])
        changed += t.tags != before
    return changed
