"""Audio fingerprinting (fpcalc + AcoustID) and the Smart Identify decision."""
import asyncio, json, os, re, shutil, subprocess
from lookup.normalize import build_query

HIGH, MEDIUM = 90, 75
JUNK = re.compile(r"(unknown( artist| title)?|track ?\d*|audio ?track ?\d*|untitled|various( artists)?|\d+)?", re.I)

def useful(q):
    return all(not JUNK.fullmatch((v or "").strip()) for v in (q.artist, q.title))

def fingerprint(path, cache_dir):
    exe = shutil.which("fpcalc") or next((p for p in ("/usr/local/bin/fpcalc", "/opt/homebrew/bin/fpcalc")
                                          if os.path.exists(p)), None)
    if not exe: raise RuntimeError("fpcalc not found. Install it with: brew install chromaprint")
    st = os.stat(path); key = f"{path}|{st.st_size}|{st.st_mtime}"
    store = os.path.join(cache_dir, "fingerprints.json")
    try:
        with open(store) as f: cache = json.load(f)
    except (OSError, ValueError): cache = {}
    if key not in cache:
        p = subprocess.run([exe, "-json", path], capture_output=True, text=True, timeout=120)
        if p.returncode: raise RuntimeError("Could not read the audio (corrupt or unsupported file)")
        cache[key] = json.loads(p.stdout)
        os.makedirs(cache_dir, exist_ok=True)
        with open(store, "w") as f: json.dump(cache, f)
    return cache[key]

async def acoustid(svc, fp, key):
    if not key: raise RuntimeError("Enter your AcoustID API key first")
    data = await svc.http.get_json("https://api.acoustid.org/v2/lookup", params={
        "client": key, "meta": "recordings", "duration": int(fp["duration"]), "fingerprint": fp["fingerprint"]})
    if not data or data.get("status") != "ok":
        raise RuntimeError("AcoustID: " + str((data or {}).get("error", {}).get("message", "request failed")))
    out = {}
    for r in data.get("results", []):
        for rec in r.get("recordings", []):
            artist = "".join(a["name"] + a.get("joinphrase", "") for a in rec.get("artists", []))
            if artist and rec.get("title"):
                out.setdefault(rec["id"], {"mbid": rec["id"], "artist": artist, "title": rec["title"],
                                           "score": round(r["score"] * 100)})
    return sorted(out.values(), key=lambda m: -m["score"])[:5]

def same(a, b):
    n = lambda s: re.sub(r"\W+", "", s.lower())
    return n(a.artist) == n(b.artist) and n(a.title) == n(b.title)

async def identify(svc, track, key, mode, allow_audio, say):
    """Returns dict(status, score, method, result, others). mode: 'smart' or 'audio'."""
    say("Reading MP3 metadata...")
    q = build_query(track.tags, track.path, track.duration, track.ids)
    meta = None
    if mode == "smart" and useful(q):
        say("Searching music databases...")
        meta = await svc.lookup(q)
        if meta.best and meta.best.score >= HIGH:
            return dict(status="High", score=meta.best.score, method="Metadata", result=meta, others=[])
    m = meta.best if meta else None
    fallback = dict(status="Needs review" if m else "Not identified", score=m.score if m else 0,
                    method="Metadata", result=meta if m else None, others=[])
    if not allow_audio: return fallback
    say("Generating audio fingerprint...")
    fp = await asyncio.to_thread(fingerprint, track.path, svc_cache(svc))
    say("Searching AcoustID...")
    matches = await acoustid(svc, fp, key)
    if not matches: return fallback
    say("Verifying recording and release year...")
    results = []
    for a in matches[:3]:
        r = await svc.lookup(build_query({"artist": a["artist"], "title": a["title"]}, "", track.duration,
                                         {"mbid": a["mbid"]}))
        c = next((c for c in r.candidates if c.id == a["mbid"]), None)
        if c: r.best = c; results.append((a, r))
    if not results: return fallback
    a, res = results[0]; score = a["score"]; method = "Audio"; review = False
    review = any(x["score"] >= score - 10 and not same(res.best, r.best) for x, r in results[1:])
    if m:
        if m.id == res.best.id or same(m, res.best): score, method = min(100, max(score, m.score) + 5), "Combined"
        elif m.score >= MEDIUM: review = True; method = "Conflict"
    return dict(status="High" if score >= HIGH and not review else "Needs review", score=score, method=method,
                result=res, others=[r for _, r in results[1:]] + ([meta] if m and method != "Combined" else []))

def svc_cache(svc):
    return svc.cfg.cache_dir
