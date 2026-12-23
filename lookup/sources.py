"""MusicBrainz, Cover Art Archive, iTunes Search and Discogs adapters."""
from __future__ import annotations
import re, struct
from .models import Candidate, Release, Artwork
from .normalize import parse_title, norm
from .releases import COMP_TITLE_RE

MB = "https://musicbrainz.org/ws/2"
CAA = "https://coverartarchive.org"
ITUNES = "https://itunes.apple.com/search"
DISCOGS = "https://api.discogs.com/database/search"

def lucene(s: str) -> str:
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", s or "")

def credit(ac) -> str:
    return "".join((a.get("name") or a.get("artist", {}).get("name", "")) + a.get("joinphrase", "") for a in (ac or []))

# ---------------------------------------------------------------- MusicBrainz
def mb_release(r: dict) -> Release:
    rg = r.get("release-group") or {}
    return Release(id=r.get("id", ""), title=r.get("title", ""), date=r.get("date", "") or "",
                   status=r.get("status", "") or "", rg_id=rg.get("id", ""),
                   primary=rg.get("primary-type", "") or "", secondary=list(rg.get("secondary-types") or []),
                   country=r.get("country", "") or "")

def mb_candidate(rec: dict) -> Candidate:
    title = rec.get("title", ""); dis = rec.get("disambiguation", "") or ""
    base, ver, _ = parse_title(title)
    if ver.kind == "unknown" and dis:            # e.g. disambiguation "extended mix", "live, 1988-05-01"
        _, v2, _ = parse_title(f"x ({dis.split(',')[0]})")
        if v2.kind != "unknown": ver = v2
    return Candidate(source="musicbrainz", id=rec["id"], artist=credit(rec.get("artist-credit")), title=title,
                     duration=(rec["length"] / 1000.0) if rec.get("length") else None, version=ver,
                     base_title=base, isrcs=list(rec.get("isrcs") or []),
                     releases=[mb_release(r) for r in rec.get("releases") or []],
                     first_release_date=rec.get("first-release-date", "") or "")

async def mb_search(http, artist, title, extra="", limit=25):
    """Lucene search. extra e.g. 'NOT secondarytype:compilation' narrows to original releases."""
    q = f'recording:"{lucene(title)}"'
    if artist: q += f' AND artist:"{lucene(artist)}"'
    if extra: q += f" AND {extra}"
    data = await http.get_json(f"{MB}/recording", {"query": q, "fmt": "json", "limit": limit})
    recs = (data or {}).get("recordings", [])
    if not recs and artist:   # loosen: un-quoted terms tolerate spelling/punctuation differences
        q = f"recording:({lucene(title)}) AND artist:({lucene(artist)})"
        data = await http.get_json(f"{MB}/recording", {"query": q, "fmt": "json", "limit": limit})
        recs = (data or {}).get("recordings", [])
    return [mb_candidate(r) for r in recs if r.get("id")]

async def mb_recording(http, mbid):
    rec = await http.get_json(f"{MB}/recording/{mbid}", {"inc": "artist-credits+isrcs", "fmt": "json"})
    return mb_candidate(rec) if rec and rec.get("id") else None

async def mb_isrc(http, isrc):
    data = await http.get_json(f"{MB}/isrc/{isrc}", {"inc": "artist-credits", "fmt": "json"})
    return [mb_candidate(r) for r in (data or {}).get("recordings", []) if r.get("id")]

async def mb_releases(http, mbid, pages=3):
    """Browse ALL releases of a recording, with release-group types (search results can be partial)."""
    out = []
    for p in range(pages):
        data = await http.get_json(f"{MB}/release", {"recording": mbid, "inc": "release-groups", "fmt": "json",
                                                       "limit": 100, "offset": p * 100})
        if not data: break
        out += [mb_release(r) for r in data.get("releases", [])]
        if len(out) >= data.get("release-count", 0): break
    return out

async def caa_front_url(http, kind, mbid):
    if not mbid: return None
    data = await http.get_json(f"{CAA}/{kind}/{mbid}")
    imgs = (data or {}).get("images", [])
    front = [i for i in imgs if i.get("front")] or [i for i in imgs if "Front" in (i.get("types") or [])]
    if not front: return None
    th = front[0].get("thumbnails") or {}
    return th.get("1200") or front[0].get("image") or th.get("large") or th.get("500")

# ---------------------------------------------------------------- iTunes
async def itunes_search(http, artist, title, limit=15):
    data = await http.get_json(ITUNES, {"term": f"{artist} {title}".strip(), "media": "music",
                                        "entity": "song", "limit": limit})
    out = []
    for it in (data or {}).get("results", []):
        if it.get("kind") != "song": continue
        t = it.get("trackName", ""); base, ver, _ = parse_title(t)
        album = it.get("collectionName", "") or ""; date = (it.get("releaseDate") or "")[:10]
        comp = (it.get("collectionArtistName", "") or "").lower() == "various artists" or bool(COMP_TITLE_RE.search(album))
        c = Candidate(source="itunes", id=str(it.get("trackId", "")), artist=it.get("artistName", ""), title=t,
                      album=album, duration=(it["trackTimeMillis"] / 1000.0) if it.get("trackTimeMillis") else None,
                      version=ver, base_title=base, release_year=int(date[:4]) if date[:4].isdigit() else None)
        c.year, c.year_kind = None, "Unknown"
        c.year_notes = [f"iTunes date {date[:4] or '?'} is the date of this {'compilation' if comp else 'release'} "
                        "and may be a reissue – not used as original year"]
        art = it.get("artworkUrl100") or ""
        if art: c.artwork_urls = [("iTunes" + (" (compilation)" if comp else ""), re.sub(r"\d+x\d+bb", "1200x1200bb", art))]
        c.partial = False
        out.append(c)
    return out

# ---------------------------------------------------------------- Discogs
async def discogs_search(http, token, artist, title):
    if not token: return []
    data = await http.get_json(DISCOGS, {"type": "master", "artist": artist, "track": title, "per_page": 10},
                               headers={"Authorization": f"Discogs token={token}"})
    out = []
    base, ver, _ = parse_title(title)
    for it in (data or {}).get("results", []):
        a, _, alb = (it.get("title", "") or "").partition(" - ")
        fmts = [x.lower() for x in it.get("format") or []]
        comp = "compilation" in fmts or bool(COMP_TITLE_RE.search(alb))
        yr = int(it["year"]) if str(it.get("year", "")).isdigit() and int(it["year"]) > 0 else None
        c = Candidate(source="discogs", id=str(it.get("master_id") or it.get("id")), artist=re.sub(r"\s*\(\d+\)$", "", a),
                      title=title, album=alb, version=ver, base_title=base, release_year=yr, partial=True)
        if yr and not comp:
            c.year, c.year_kind = yr, "Discogs master (earliest release of that album/single)"
            c.year_notes = ["Track matched via Discogs tracklist search; title not individually verified"]
        else:
            c.year, c.year_kind = None, "Unknown"
            c.year_notes = ["Discogs result is a compilation" if comp else "Discogs gave no year"]
        if it.get("cover_image") and "spacer.gif" not in it["cover_image"]:
            c.artwork_urls = [("Discogs" + (" (compilation)" if comp else ""), it["cover_image"])]
        out.append(c)
    return out

# ---------------------------------------------------------------- images
def image_info(b: bytes):
    """-> (mime, width, height) from PNG/JPEG headers without needing Pillow."""
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        w, h = struct.unpack(">II", b[16:24]); return "image/png", w, h
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF: i += 1; continue
            m = b[i + 1]
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7: i += 2; continue
            ln = struct.unpack(">H", b[i + 2:i + 4])[0]
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", b[i + 5:i + 9]); return "image/jpeg", w, h
            i += 2 + ln
        return "image/jpeg", 0, 0
    return "", 0, 0
