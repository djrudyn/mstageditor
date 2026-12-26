"""Genre lookup: MusicBrainz, Discogs and Last.fm evidence, mapped to DJ genres and scored."""
import json, os, re
from lookup.normalize import build_query

HIGH, MEDIUM = 90, 75
WEIGHT = {"recording": 85, "discogs": 80, "lastfm": 72, "release group": 60, "artist": 40}
BROAD = {"Electronic", "Dance", "Pop"}
MB = "https://musicbrainz.org/ws/2/"
# DJ genre -> subgenres. Extra spellings go in ALIASES. Users edit the saved JSON copy.
TREE = {"House": "Deep House|Tech House|Funky House|Progressive House|Afro House|Soulful House",
        "Amapiano": "Amapiano", "Dance": "Eurodance", "Pop": "Dance Pop", "Trance": "Trance|Psytrance",
        "Drum & Bass": "Drum & Bass", "Hip Hop": "Hip Hop", "R&B": "Contemporary R&B", "Afrobeats": "Afrobeats",
        "Kwaito": "Kwaito", "Gqom": "Gqom", "Rock": "Pop Rock|Classic Rock", "Electronic": ""}
ALIASES = {"drum and bass": "Drum & Bass", "dnb": "Drum & Bass", "psy-trance": "Psytrance", "rnb": "Contemporary R&B",
           "rhythm & blues": "Contemporary R&B", "afrobeat": "Afrobeats", "euro house": "Eurodance", "rap": "Hip Hop"}

def key(s): return re.sub(r"[^a-z0-9&]", "", s.lower())

def mapping(folder):
    path = os.path.join(folder, "genres.json")
    if not os.path.exists(path):                       # never overwrite the user's edits
        m = {}
        for g, subs in TREE.items():
            m[g.lower()] = [g, ""]
            for s in filter(None, subs.split("|")): m[s.lower()] = [g, "" if s == g else s]
        for a, t in ALIASES.items(): m[a] = m[t.lower()]
        os.makedirs(folder, exist_ok=True)
        with open(path, "w") as f: json.dump(m, f, indent=1)
    with open(path) as f: return {key(k): tuple(v) for k, v in json.load(f).items()}

def rank(evidence, table):
    """evidence: [(source, provider, tag)]. Returns [(score, genre, subgenre)], best first."""
    found = {}
    for source, provider, tag in evidence:
        hit = table.get(key(tag))
        if hit:
            best = found.setdefault(hit, {}); best[provider] = max(best.get(provider, 0), WEIGHT[source])
    subbed = {g for g, s in found if s}
    out = []
    for (g, s), by in found.items():
        score = min(100, max(by.values()) + 12 * (len(by) - 1))
        if not s and (g in BROAD or g in subbed): score = int(score * 0.7)    # prefer the specific style
        out.append((score, g, s))
    out.sort(key=lambda x: (-x[0], not x[2], x[1]))
    if len(out) > 1 and out[1][1] not in BROAD and out[0][1] != out[1][1] and out[0][0] - out[1][0] <= 10:
        out[0] = (min(out[0][0], MEDIUM - 1),) + out[0][1:]                  # conflicting: review
    return out

async def lookup(svc, t, discogs_token, lastfm_key, say):
    say("Identifying recording...")
    q = build_query(t.tags, t.path, t.duration, t.ids)
    res = t.lookup or await svc.lookup(q, with_art=False)
    c = res.best if res and res.best and res.best.score >= MEDIUM else None
    artist, title = (c.artist, c.title) if c else (q.artist, q.title)
    if not artist or not title: return dict(ranked=[], sources={}, errors=["Track not identified"], remix=False)
    remix = q.version.kind == "remix" or bool(re.search(r"remix|bootleg|\brmx\b", t.tags.get("title", ""), re.I))
    ev, errors = [], []
    names = lambda d: [x["name"] for x in (d or {}).get("genres", []) + (d or {}).get("tags", [])]

    async def musicbrainz():
        if not c or c.source != "musicbrainz" or (remix and "remix" not in c.title.lower()): return
        d = await svc.http.get_json(MB + "recording/" + c.id, {"inc": "genres+tags+releases+release-groups+artists", "fmt": "json"}) or {}
        ev.extend(("recording", "MusicBrainz", n) for n in names(d))
        if remix: return                                  # never inherit the original's genre
        groups = [r["release-group"] for r in d.get("releases", []) if r.get("release-group")
                  and "Compilation" not in r["release-group"].get("secondary-types", [])]
        for level, kind, items in (("release group", "release-group", groups[:1]),
                                   ("artist", "artist", [a["artist"] for a in d.get("artist-credit", [])[:1]])):
            for x in items:
                more = await svc.http.get_json(f"{MB}{kind}/{x['id']}", {"inc": "genres", "fmt": "json"})
                ev.extend((level, "MusicBrainz", n) for n in names(more))

    async def discogs():
        if not discogs_token: return
        d = await svc.http.get_json("https://api.discogs.com/database/search",
                                    {"artist": artist, "track": title, "type": "release", "per_page": 10},
                                    {"Authorization": f"Discogs token={discogs_token}"}) or {}
        who = key(q.version.remixer or "")
        hits = [r for r in d.get("results", []) if "Compilation" not in r.get("format", [])
                and (not remix or (who and who in key(r.get("title", "") + title)))]
        for r in hits[:5]: ev.extend(("discogs", "Discogs", n) for n in r.get("style", []) + r.get("genre", []))

    async def lastfm():
        if not lastfm_key: return
        d = await svc.http.get_json("https://ws.audioscrobbler.com/2.0/", {"method": "track.getTopTags",
            "artist": artist, "track": title, "api_key": lastfm_key, "format": "json"}) or {}
        ev.extend(("lastfm", "Last.fm", x["name"]) for x in d.get("toptags", {}).get("tag", [])[:10]
                  if int(x.get("count", 0)) >= 10)

    for name, provider in (("MusicBrainz", musicbrainz), ("Discogs", discogs), ("Last.fm", lastfm)):
        say(f"Searching {name}...")
        try: await provider()
        except Exception as e: errors.append(f"{name}: {e}")      # carry on with the others
    table = mapping(os.path.dirname(svc.cfg.cache_dir))
    sources = {}
    for _, p, n in ev:
        if key(n) in table and n not in sources.setdefault(p, []): sources[p].append(n)
    return dict(ranked=rank(ev, table), sources=sources, errors=errors, remix=remix)
