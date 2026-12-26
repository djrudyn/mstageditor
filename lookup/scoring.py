"""Confidence scoring of candidates against a query."""
from __future__ import annotations
from .models import Query, Candidate, Version
from .normalize import title_sim, artist_sim, sim, norm

SAME_AS_ORIGINAL = {"unknown", "original", "remaster"}

def version_compat(q: Version, c: Version):
    """-> (score 0..1, mismatch?, reason). A mismatch caps the total below 'medium'."""
    qk = q.kind; ck = "original" if c.kind == "unknown" else c.kind
    if qk in SAME_AS_ORIGINAL:
        if ck in ("original", "remaster"): return 1.0, False, ""
        if ck == "radio": return 0.75, False, ""
        return (0.3 if qk == "unknown" else 0.0), True, f"candidate is a {c.label or ck} version; the file is not marked as one"
    if qk == "remix":
        if ck != "remix": return 0.0, True, "file is a remix but candidate is not"
        if q.remixer and c.remixer:
            return (1.0, False, "") if sim(norm(q.remixer), norm(c.remixer)) >= 0.8 else (0.15, True, f"different remixer ({c.remixer})")
        return 0.7, False, ""
    if qk == ck: return 1.0, False, ""
    if qk == "radio" and ck in ("original", "remaster"): return 0.7, False, ""
    if {qk, ck} == {"extended", "club"}: return 0.5, True, "extended vs club mix"
    return 0.0, True, f"version differs (file: {q.label}, candidate: {c.label or ck})"

def duration_score(a, b, cfg):
    if not a: return None                 # file length unknown: ignore this component
    if not b: return 0.5                  # candidate length unknown: neutral, so known-good lengths rank higher
    d = abs(a - b)
    if d <= cfg.duration_full_tol: return 1.0
    if d >= cfg.duration_zero_tol: return 0.0
    return 1.0 - (d - cfg.duration_full_tol) / (cfg.duration_zero_tol - cfg.duration_full_tol)

def score(q: Query, c: Candidate, cfg) -> Candidate:
    w = cfg.weights; parts = {}; flags = []
    parts["title"] = min(title_sim(q.base_title or q.title, c.base_title or c.title), 0.85 if c.partial else 1.0)
    parts["artist"] = artist_sim(q.artist, c.artist) if q.artist else None
    vs, mismatch, why = version_compat(q.version, c.version); parts["version"] = vs
    parts["duration"] = None if cfg.ignore_duration else duration_score(q.duration, c.duration, cfg)
    alb = title_sim(q.album, c.album) if q.album and c.album else None
    parts["album"] = alb if alb is not None and alb >= 0.8 else None    # album is a bonus only (DJ files often carry compilation names)
    used = {k: v for k, v in parts.items() if v is not None}
    s = 100.0 * sum(w[k] * v for k, v in used.items()) / sum(w[k] for k in used)
    if parts["title"] < 0.6: s = min(s, 50); flags.append("title differs")
    if parts["artist"] is not None and parts["artist"] < 0.5: s = min(s, 55); flags.append("artist differs")
    if parts["duration"] is not None and parts["duration"] == 0: flags.append(f"duration differs ({c.duration:.0f}s vs {q.duration:.0f}s)")
    if mismatch: s = min(s, cfg.mismatch_cap); flags.append(why)
    # exact identifiers override heuristics
    if q.isrc and q.isrc in [i.upper() for i in c.isrcs]: s = max(s, 97.0); parts["isrc"] = 1.0; flags = [f for f in flags if "version" not in f and "remix" not in f]
    if q.mbid and q.mbid == c.id and c.source == "musicbrainz": s = 100.0; parts["mbid"] = 1.0; flags = []
    c.score = round(s, 1); c.breakdown = {k: (round(v, 2) if v is not None else None) for k, v in parts.items()}; c.flags = flags
    return c
