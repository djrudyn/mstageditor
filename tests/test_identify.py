import asyncio, types
import identify
from lookup.normalize import build_query

def run(monkeypatch, tags, meta_score, audio):
    cand = lambda i, a, s: types.SimpleNamespace(id=i, artist=a, title="Song", score=s)
    class Svc:
        cfg = types.SimpleNamespace(cache_dir="")
        async def lookup(self, q):
            c = cand(q.mbid, q.artist, 80) if q.mbid else cand("m", "Meta", meta_score)
            return types.SimpleNamespace(best=c, candidates=[c])
    async def fake(*a): return audio
    monkeypatch.setattr(identify, "acoustid", fake)
    monkeypatch.setattr(identify, "fingerprint", lambda *a: {})
    t = types.SimpleNamespace(tags=tags, path="/x/TRACK_00452.mp3", duration=200, ids={})
    return asyncio.run(identify.identify(Svc(), t, "k", "smart", True, lambda s: None))

GOOD = {"artist": "Meta", "title": "Song"}
hit = lambda i, a: {"mbid": i, "artist": a, "title": "Song", "score": 95}

def test_good_tags_skip_audio(monkeypatch):
    assert run(monkeypatch, GOOD, 96, [])["method"] == "Metadata"

def test_missing_tags_use_audio(monkeypatch):
    r = run(monkeypatch, {}, 0, [hit("a", "Whitney")])
    assert (r["method"], r["status"]) == ("Audio", "High")

def test_conflict_and_multiple_need_review(monkeypatch):
    assert run(monkeypatch, GOOD, 80, [hit("a", "Other")])["method"] == "Conflict"
    assert run(monkeypatch, {}, 0, [hit("a", "One"), hit("b", "Two")])["status"] == "Needs review"

def test_no_match(monkeypatch):
    assert run(monkeypatch, {}, 0, [])["status"] == "Not identified"

def test_placeholders():
    assert not identify.useful(build_query({"artist": "Unknown Artist", "title": "Track 01"}))
    assert identify.useful(build_query({"artist": "Various Production", "title": "Unknown Pleasures"}))
