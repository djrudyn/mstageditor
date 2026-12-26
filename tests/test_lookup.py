"""Lookup tests against a fake MusicBrainz / Cover Art Archive / iTunes / Discogs server."""
import asyncio, json, struct, zlib, urllib.parse as up
import httpx, pytest
from lookup import LookupConfig, build_query, parse_title
from lookup.service import LookupService
from lookup.scoring import score, version_compat
from lookup.models import Candidate, Version, Query
from lookup.releases import compute_original_year, artwork_plan
from lookup.models import Release

def png(w, h):
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + c(b"IEND", b"")

def rel(id, title, date, primary="Album", secondary=(), rg=None, status="Official"):
    return {"id": id, "title": title, "date": date, "status": status,
            "release-group": {"id": rg or "rg-" + id, "primary-type": primary, "secondary-types": list(secondary)}}

AC = lambda name: [{"name": name, "joinphrase": "", "artist": {"id": "a", "name": name}}]
RECS = {
  # classic: single 1987, album 1987, Greatest Hits 2005, 2022 remaster of the album
  "rec-ngg": {"id": "rec-ngg", "title": "Never Gonna Give You Up", "length": 213000, "artist-credit": AC("Rick Astley"),
              "first-release-date": "1987-07-27", "isrcs": ["GBARL9300135"],
              "releases": [rel("r-gh", "Greatest Hits", "2005-03-01", "Album", ["Compilation"])]},
  "rec-ngg-live": {"id": "rec-ngg-live", "title": "Never Gonna Give You Up", "disambiguation": "live, 1988",
              "length": 230000, "artist-credit": AC("Rick Astley"), "releases": [rel("r-live", "Live in Tokyo", "1989", "Album", ["Live"])]},
  # remix case
  "rec-orig": {"id": "rec-orig", "title": "Show Me Love", "length": 250000, "artist-credit": AC("Robin S"),
               "releases": [rel("r-o1", "Show Me Love", "1990-01-01", "Single")]},
  "rec-rmx": {"id": "rec-rmx", "title": "Show Me Love (Stonebridge remix)", "length": 260000, "artist-credit": AC("Robin S"),
              "releases": [rel("r-x1", "Show Me Love (remixes)", "1992-05-01", "Single", ["Remix"]),
                           rel("r-x2", "90s Dance Anthems", "2008", "Album", ["Compilation"])]},
  # only on a compilation, unmerged duplicate exists on the 1987 album
  "rec-comp": {"id": "rec-comp", "title": "Comp Song", "length": 200000, "artist-credit": AC("Band"),
               "releases": [rel("r-c", "Hits of the 80s", "2005", "Album", ["Compilation"])]},
  "rec-comp-alb": {"id": "rec-comp-alb", "title": "Comp Song", "length": 201000, "artist-credit": AC("Band"),
               "releases": [rel("r-ca", "First Album", "1987-04-01", "Album")]},
  "rec-lonely": {"id": "rec-lonely", "title": "Lonely Song", "length": 180000, "artist-credit": AC("Solo"),
               "releases": [rel("r-l", "Now That's What I Call Music 12", "2003", "Album", ["Compilation"])]},
}
FULL_RELEASES = {
  "rec-ngg": [rel("r-s", "Never Gonna Give You Up", "1987-07-27", "Single", rg="rg-single"),
              rel("r-a", "Whenever You Need Somebody", "1987-11-16", "Album", rg="rg-album"),
              rel("r-a22", "Whenever You Need Somebody (2022 Remaster)", "2022-02-04", "Album", rg="rg-album"),
              rel("r-gh", "Greatest Hits", "2005-03-01", "Album", ["Compilation"]),
              rel("r-boot", "Bootleg", "1986", "Album", status="Bootleg")],
}
SEARCH = {"never gonna give you up": ["rec-ngg", "rec-ngg-live"], "show me love": ["rec-orig", "rec-rmx"],
          "comp song": ["rec-comp", "rec-comp-alb"], "lonely song": ["rec-lonely"]}
CAA = {"r-s": 1200, "rg-album": 1200, "r-gh": 1200, "r-x1": 500}

class FakeNet:
    def __init__(self): self.calls = []; self.fail_first = 0
    def __call__(self, req: httpx.Request):
        u = req.url; path = u.path; qs = dict(up.parse_qsl(u.query.decode()))
        self.calls.append(str(u))
        if self.fail_first: self.fail_first -= 1; return httpx.Response(503, headers={"Retry-After": "0"})
        if u.host == "musicbrainz.org":
            assert "MSTagEditor" in req.headers["User-Agent"]
            if path == "/ws/2/recording":
                q = qs["query"].lower(); hits = []
                for k, ids in SEARCH.items():
                    if k in q: hits = ids
                return httpx.Response(200, json={"recordings": [RECS[i] for i in hits]})
            if path.startswith("/ws/2/recording/"):
                rid = path.rsplit("/", 1)[1]
                return httpx.Response(200, json={k: v for k, v in RECS[rid].items() if k != "releases"}) if rid in RECS else httpx.Response(404)
            if path == "/ws/2/release":
                rid = qs["recording"]; rs = FULL_RELEASES.get(rid, RECS[rid]["releases"])
                return httpx.Response(200, json={"releases": rs, "release-count": len(rs)})
            if path.startswith("/ws/2/isrc/"):
                return httpx.Response(200, json={"recordings": [RECS["rec-ngg"]]})
        if u.host == "coverartarchive.org":
            mbid = path.rsplit("/", 1)[1]
            if mbid not in CAA: return httpx.Response(404)
            n = CAA[mbid]
            return httpx.Response(200, json={"images": [{"front": True, "image": f"https://img.test/{mbid}-orig.png",
                     "thumbnails": ({"1200": f"https://img.test/{mbid}-1200.png"} if n >= 1200 else {"500": f"https://img.test/{mbid}-500.png"})}]})
        if u.host == "img.test":
            n = 1200 if "1200" in path or "orig" in path else 500
            return httpx.Response(200, content=png(n, n))
        if u.host == "itunes.apple.com":
            return httpx.Response(200, headers={"content-type": "text/javascript"}, content=json.dumps({"results": [
                {"kind": "song", "trackId": 1, "artistName": "Nobody", "trackName": "Unfindable", "collectionName": "Unfindable - Single",
                 "releaseDate": "2019-01-01T08:00:00Z", "trackTimeMillis": 199000,
                 "artworkUrl100": "https://img.test/it/100x100bb.jpg"}]}).encode())
        return httpx.Response(404)

@pytest.fixture
def env(tmp_path):
    cfg = LookupConfig(cache_dir=str(tmp_path / "cache"), backoff_base=0.01, ignore_duration=False,
                       rate_intervals={k: 0 for k in ("musicbrainz", "coverartarchive", "itunes", "discogs", "images")})
    return cfg, FakeNet()

def run(cfg, net, q, **kw):
    async def go():
        async with LookupService(cfg, httpx.MockTransport(net)) as s: return await s.lookup(q, **kw), s.http.stats
    return asyncio.run(go())

# ------------------------------------------------------------------ original year
def test_original_year_ignores_compilation_and_remaster(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Rick Astley", "title": "Never Gonna Give You Up"}, duration=213.5))
    b = r.best
    assert b.id == "rec-ngg" and b.year == 1987 and b.year_kind == "Original single release"
    assert r.confidence == "high" and r.auto_selected
    assert any("Ignored" in n for n in b.year_notes)          # 2005 comp + 2022 remaster were ignored
    assert r.artwork.width == 1200 and "original single" in r.artwork.source

def test_live_recording_not_preferred_for_studio_file(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Rick Astley", "title": "Never Gonna Give You Up"}, duration=213))
    live = next(c for c in r.candidates if c.id == "rec-ngg-live")
    assert live.version.kind == "live" and live.score <= cfg.mismatch_cap

def test_remix_gets_remix_year_not_original(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Robin S", "title": "Show Me Love (Stonebridge Remix)"}, duration=259))
    assert r.best.id == "rec-rmx" and r.best.year == 1992 and r.best.year_kind.startswith("Remix")
    orig = next(c for c in r.candidates if c.id == "rec-orig")
    assert orig.score < cfg.medium_threshold and any("remix" in f for f in orig.flags)

def test_remixer_from_tpe4_field(env):
    cfg, net = env
    q = build_query({"artist": "Robin S", "title": "Show Me Love", "remixer": "StoneBridge"}, duration=260)
    assert q.version.kind == "remix"
    r, _ = run(cfg, net, q)
    assert r.best.id == "rec-rmx"

def test_plain_file_never_silently_matched_to_remix(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Robin S", "title": "Show Me Love"}, duration=250))
    assert r.best.id == "rec-orig"
    rmx = next(c for c in r.candidates if c.id == "rec-rmx")
    assert rmx.score <= cfg.mismatch_cap

def test_compilation_only_uses_equivalent_recording(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Band", "title": "Comp Song"}, duration=200))
    # ties are broken in favour of the copy with a real album release; either way the year is 1987
    assert r.best.year == 1987
    comp = next(c for c in r.candidates if c.id == "rec-comp")
    assert comp.score == r.best.score

def test_compilation_only_without_evidence_is_unknown(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Solo", "title": "Lonely Song"}, duration=180))
    assert r.best.year is None and r.best.year_text == "Unknown"
    assert any("compilation" in n for n in r.best.year_notes)

def test_isrc_match(env):
    cfg, net = env
    q = build_query({"artist": "R. Astley", "title": "Never gonna give u up"}, ids={"isrc": "GBARL9300135"})
    r, _ = run(cfg, net, q)
    assert r.best.id == "rec-ngg" and r.best.score >= 97

# ------------------------------------------------------------------ fallbacks / network
def test_itunes_fallback_year_unknown_and_hires_art(env):
    cfg, net = env
    r, _ = run(cfg, net, build_query({"artist": "Nobody", "title": "Unfindable"}, duration=199))
    assert r.best.source == "itunes" and r.best.year is None and r.best.release_year == 2019
    assert r.artwork and r.artwork.width == 1200 and "1200x1200bb" in r.artwork.url

def test_retry_on_503_and_cache(env):
    cfg, net = env
    net.fail_first = 2
    q = build_query({"artist": "Robin S", "title": "Show Me Love"}, duration=250)
    r, st = run(cfg, net, q, with_art=False)
    assert r.best.id == "rec-orig" and st["retries"] == 2
    n = len(net.calls)
    r2, st2 = run(cfg, net, q, with_art=False)
    assert len(net.calls) == n and st2["cache_hits"] > 0   # second run fully from local cache

def test_network_failure_is_reported_not_raised(env):
    cfg, net = env
    cfg.retries = 1; net.fail_first = 99
    r, _ = run(cfg, net, build_query({"artist": "A", "title": "B"}))
    assert r.error and r.best is None

def test_timeout_is_retried(env):
    cfg, net = env
    state = {"n": 0}
    def flaky(req):
        state["n"] += 1
        if state["n"] == 1: raise httpx.ReadTimeout("slow", request=req)
        return net(req)
    async def go():
        async with LookupService(cfg, httpx.MockTransport(flaky)) as s:
            return await s.lookup(build_query({"artist": "Robin S", "title": "Show Me Love"}), with_art=False)
    assert asyncio.run(go()).best.id == "rec-orig"

def test_rate_limiter_spacing(env):
    cfg, net = env
    cfg.rate_intervals["musicbrainz"] = 0.2
    import time
    async def go():
        async with LookupService(cfg, httpx.MockTransport(net)) as s:
            t0 = time.monotonic()
            await asyncio.gather(*(s.http.get_json(f"https://musicbrainz.org/ws/2/recording/rec-orig?x={i}") for i in range(4)))
            return time.monotonic() - t0
    assert asyncio.run(go()) >= 0.6

def test_lookup_many(env):
    cfg, net = env
    qs = [build_query({"artist": "Robin S", "title": "Show Me Love"}), build_query({"artist": "Band", "title": "Comp Song"})]
    async def go():
        async with LookupService(cfg, httpx.MockTransport(net)) as s: return await s.lookup_many(qs)
    out = asyncio.run(go())
    assert [r.best.id for r in out] == ["rec-orig", "rec-comp-alb"] and out[1].best.year == 1987

# ------------------------------------------------------------------ scoring / thresholds
def test_thresholds_configurable_and_validated():
    cfg = LookupConfig(high_threshold=95, medium_threshold=80)
    assert cfg.label(92) == "medium" and cfg.label(96) == "high" and cfg.label(79) == "manual"
    assert LookupConfig().label(90) == "high" and LookupConfig().label(89.9) == "medium" and LookupConfig().label(74.9) == "manual"
    with pytest.raises(ValueError): LookupConfig(high_threshold=70, medium_threshold=80).validate()
    with pytest.raises(ValueError): LookupConfig(mismatch_cap=80).validate()

def test_config_file_roundtrip(tmp_path):
    p = str(tmp_path / "c.json"); LookupConfig(high_threshold=93).save(p)
    assert LookupConfig.load(p).high_threshold == 93

def test_version_rules():
    V = Version
    assert version_compat(V("extended"), V("unknown"))[1] is True
    assert version_compat(V("remix", "a"), V("remix", "b"))[1] is True
    assert version_compat(V("remaster"), V("unknown")) == (1.0, False, "")
    assert version_compat(V("original"), V("remaster"))[0] == 1.0

def test_featured_and_accents_scoring():
    cfg = LookupConfig()
    q = build_query({"artist": "Beyonce feat. Jay-Z", "title": "Crazy In Love"}, duration=236)
    c = Candidate("musicbrainz", "x", "Beyoncé feat. JAY‐Z", "Crazy in Love", duration=235.5, base_title="Crazy in Love")
    assert score(q, c, cfg).score >= 90

def test_ambiguous_top_matches_not_auto(env):
    cfg, net = env
    RECS["rec-dup"] = dict(RECS["rec-orig"], id="rec-dup", title="Show Me Love", length=250500,
                           releases=[rel("r-d", "Different", "2001", "Album")])
    SEARCH["show me love"].append("rec-dup")
    try:
        r, _ = run(cfg, net, build_query({"artist": "Robin S", "title": "Show Me Love"}, duration=250), with_art=False)
        assert r.confidence == "high" and not r.auto_selected
    finally:
        SEARCH["show me love"].remove("rec-dup"); del RECS["rec-dup"]

def test_artwork_priority_and_reissue_detection():
    c = Candidate("musicbrainz", "x", "A", "T", releases=[Release(**{k: v for k, v in {
        "id": i, "title": t, "date": d, "rg_id": rg, "primary": p, "secondary": s}.items()}) for i, t, d, rg, p, s in [
        ("c", "Best Of", "2005", "rg3", "Album", ["Compilation"]), ("a2", "LP (Remaster)", "2010", "rg2", "Album", []),
        ("a", "LP", "1987-11", "rg2", "Album", []), ("s", "T", "1987-07", "rg1", "Single", [])]])
    compute_original_year(c)
    assert c.year == 1987
    plan = artwork_plan(c)
    assert [r.id for _, _, r in plan] == ["s", "a", "c"]
    assert "reissue" in next(r for r in c.releases if r.id == "a2").tags


def test_many_unmerged_compilation_copies(env):
    """Real-world MusicBrainz case (e.g. 'Blue Monday'): top hits are compilation-only duplicates,
    some without a length; the original 12" must still win and give the original year."""
    cfg, net = env
    for i in range(4):
        RECS[f"bm-c{i}"] = {"id": f"bm-c{i}", "title": "Blue Monday", "artist-credit": AC("New Order"),
                            "releases": [rel(f"bm-r{i}", f"Hits Vol {i}", f"200{i}", "Album", ["Compilation"])]}
    RECS["bm-orig"] = {"id": "bm-orig", "title": "Blue Monday", "length": 449000, "artist-credit": AC("New Order"),
                       "releases": [rel("bm-s", "Blue Monday", "1983-03-07", "Single")]}
    SEARCH["blue monday"] = [f"bm-c{i}" for i in range(4)]
    orig_call = net.__call__
    try:
        class Net2(FakeNet):
            def __call__(self, req):
                if req.url.path == "/ws/2/recording" and "secondarytype" in str(req.url):
                    self.calls.append(str(req.url))
                    return httpx.Response(200, json={"recordings": [RECS["bm-orig"]]})
                return super().__call__(req)
        r, _ = run(cfg, Net2(), build_query({"artist": "New Order", "title": "Blue Monday"}, duration=449), with_art=False)
        assert r.best.id == "bm-orig" and r.best.year == 1983 and r.best.year_kind == "Original single release"
        nolen = next(c for c in r.candidates if c.id == "bm-c0")
        assert nolen.score < r.best.score
    finally:
        for k in [k for k in RECS if k.startswith("bm-")]: del RECS[k]
        SEARCH.pop("blue monday")

def test_equivalent_recording_fallback(env):
    cfg, net = env
    RECS["rec-comp-alb"]["length"] = 209000      # slightly worse duration -> compilation copy ranks first
    try:
        r, _ = run(cfg, net, build_query({"artist": "Band", "title": "Comp Song"}, duration=200), with_art=False)
        assert r.best.id == "rec-comp" and r.best.year == 1987 and "equivalent" in r.best.year_kind
    finally:
        RECS["rec-comp-alb"]["length"] = 201000

def test_partial_network_failure_keeps_result(env):
    cfg, net = env
    cfg.retries = 0
    class Net3(FakeNet):
        def __call__(self, req):
            if req.url.path == "/ws/2/release": return httpx.Response(503)
            return super().__call__(req)
    r, _ = run(cfg, Net3(), build_query({"artist": "Robin S", "title": "Show Me Love"}, duration=250), with_art=False)
    assert r.best.id == "rec-orig" and r.best.year == 1990 and not r.error
    assert any("could not be completed" in n for n in r.best.year_notes)
