"""High-level lookup orchestration: search -> score -> enrich -> year -> artwork, with fallbacks."""
from __future__ import annotations
import asyncio
from .config import LookupConfig
from .http import HttpClient, LookupNetworkError, LookupAuthError
from .models import Query, Candidate, LookupResult, Artwork
from .normalize import title_sim, artist_sim
from .releases import compute_original_year, artwork_plan
from .scoring import score, version_compat
from . import sources as src

class LookupService:
    def __init__(self, cfg: LookupConfig | None = None, transport=None):
        self.cfg = (cfg or LookupConfig.load()).validate(); self.transport = transport; self.http = None

    async def __aenter__(self):
        self.http = HttpClient(self.cfg, self.transport); return self
    async def __aexit__(self, *exc):
        await self.http.aclose()

    # ------------------------------------------------------------ metadata
    async def enrich(self, c: Candidate):
        if c.source != "musicbrainz" or c.enriched: return c
        try:
            full = await src.mb_recording(self.http, c.id)
            if full:
                c.isrcs = full.isrcs or c.isrcs; c.first_release_date = full.first_release_date or c.first_release_date
                c.duration = c.duration or full.duration
            rels = await src.mb_releases(self.http, c.id, self.cfg.max_release_pages)
            if rels: c.releases = rels
            c.enriched = True
        except LookupNetworkError:
            compute_original_year(c)
            c.year_notes.append("Full MusicBrainz lookup could not be completed (network/rate limit) – "
                                "year based on search data; run Lookup again later")
            return c
        return compute_original_year(c)

    async def lookup(self, q: Query, with_art: bool | None = None) -> LookupResult:
        cfg = self.cfg; res = LookupResult(query=q)
        try:
            cands: list[Candidate] = []
            if q.mbid:
                c = await src.mb_recording(self.http, q.mbid)
                if c: cands.append(c)
            if q.isrc:
                cands += await src.mb_isrc(self.http, q.isrc)
            if q.base_title or q.title:
                cands += await src.mb_search(self.http, q.artist, q.base_title or q.title)
                if q.version.kind == "remix" and q.version.remixer:   # make sure the remix itself is in the pool
                    cands += await src.mb_search(self.http, q.artist, q.base_title,
                                                 extra=f'recording:"{src.lucene(q.version.remixer)}"')
            cands = _dedupe(cands)
            for c in cands: compute_original_year(c); score(q, c, cfg)
            cands.sort(key=_rank)
            # MusicBrainz often holds many unmerged copies of a popular song that only appear on
            # compilations; if no close candidate has a non-compilation release, search for one.
            if cands and (q.base_title or q.title):
                top = [c for c in cands if c.score >= cands[0].score - cfg.ambiguity_margin]
                if not any(_hint(c) < 9999 for c in top):
                    more = await src.mb_search(self.http, q.artist, q.base_title or q.title,
                                               extra="NOT secondarytype:compilation AND status:official")
                    for c in more: compute_original_year(c); score(q, c, cfg)
                    cands = _dedupe(cands + more); cands.sort(key=_rank)
            for c in cands[:cfg.enrich_top]:
                await self.enrich(c); score(q, c, cfg)
            cands.sort(key=_rank)
            # fallback sources when MusicBrainz has nothing convincing
            if not cands or cands[0].score < cfg.medium_threshold:
                extra = []
                if cfg.use_discogs and cfg.discogs_token:
                    try: extra += await src.discogs_search(self.http, cfg.discogs_token, q.artist, q.base_title or q.title)
                    except LookupAuthError as e: res.error = str(e)
                if cfg.use_itunes:
                    extra += await src.itunes_search(self.http, q.artist, q.base_title or q.title)
                for c in extra: score(q, c, cfg)
                cands = _dedupe(cands + extra); cands.sort(key=_rank)
            if cands and cands[0].source == "musicbrainz" and cands[0].year is None:
                await self._sibling_year(cands[0], cands, q)
            res.candidates = cands
            if cands:
                best = cands[0]; res.best = best; res.confidence = cfg.label(best.score)
                runner = cands[1] if len(cands) > 1 else None
                clear_winner = runner is None or best.score - runner.score >= cfg.ambiguity_margin or _equivalent(best, runner)
                res.auto_selected = res.confidence == "high" and clear_winner and not any(
                    "version" in f or "remix" in f for f in best.flags)
                if res.confidence == "high" and not clear_winner:
                    best.flags.append(f"ambiguous: next candidate scores {runner.score:.0f}%")
            if res.best and (cfg.fetch_art_with_lookup if with_art is None else with_art) and res.confidence != "manual":
                res.artwork = await self.find_artwork(res.best, q)
        except (LookupNetworkError, LookupAuthError) as e:
            res.error = str(e)
        return res

    async def _sibling_year(self, best: Candidate, cands, q):
        """Recording only seen on compilations? Look at equivalent recordings (same artist, title,
        version and length) that MusicBrainz has not merged, and use their earliest original year."""
        sibs = [c for c in cands if c is not best and c.source == "musicbrainz"
                and title_sim(c.base_title, best.base_title) >= 0.95 and artist_sim(c.artist, best.artist) >= 0.9
                and version_compat(best.version, c.version)[0] >= 1.0
                and (self.cfg.ignore_duration or not c.duration or not best.duration or abs(c.duration - best.duration) <= 10)]
        sibs.sort(key=lambda c: (_hint(c), c.first_release_date or "9999"))
        found = []
        for s in sibs[:self.cfg.sibling_lookups]:
            await self.enrich(s)
            if s.year: found.append(s)
        if found:
            s = min(found, key=lambda s: s.year)
            best.year, best.year_kind = s.year, s.year_kind + " (equivalent recording)"
            best.year_notes.append(f"Year from equivalent MusicBrainz recording {s.id}")
            if not best.album or best.release_year is None or best.release_year > s.year:
                best.album, best.release_year = s.album, s.release_year
            best.releases = best.releases + [r for r in s.releases if r.kind != "compilation"]

    # ------------------------------------------------------------ artwork
    async def _download(self, url, label, prio) -> Artwork | None:
        try: data = await self.http.get_bytes(url)
        except LookupNetworkError: return None
        if not data: return None
        mime, w, h = src.image_info(data)
        return Artwork(data, mime, w, h, label, url, prio) if mime else None

    async def find_artwork(self, c: Candidate, q: Query | None = None) -> Artwork | None:
        cfg = self.cfg; best: Artwork | None = None
        def better(a, b):
            if b is None: return True
            ok_a, ok_b = min(a.width, a.height) >= cfg.min_art_size, min(b.width, b.height) >= cfg.min_art_size
            return (ok_a and not ok_b) or (ok_a == ok_b and a.priority == b.priority and a.width > b.width)
        if c.source == "musicbrainz":
            if not c.enriched: await self.enrich(c)
            for prio, label, rel in artwork_plan(c)[:cfg.max_art_sources]:
                for kind, mbid in (("release", rel.id), ("release-group", rel.rg_id)):
                    url = await src.caa_front_url(self.http, kind, mbid)
                    if not url: continue
                    art = await self._download(url, f"Cover Art Archive – {label}: {rel.title} ({rel.year or '?'})", prio)
                    if art and better(art, best): best = art
                    break
                if best and min(best.width, best.height) >= cfg.min_art_size: return best
        # fallbacks: artwork carried by the candidate itself (iTunes/Discogs), then an iTunes search
        alt = list(c.artwork_urls)
        if cfg.use_itunes and q is not None and c.source != "itunes":
            for it in await src.itunes_search(self.http, c.artist, c.base_title or c.title):
                score(q, it, cfg)
                if it.score >= cfg.medium_threshold and it.artwork_urls:
                    alt += it.artwork_urls
        alt.sort(key=lambda lu: "compilation" in lu[0])        # avoid compilation art when possible
        for label, url in alt[:4]:
            art = await self._download(url, label, 4 if "compilation" not in label else 6)
            if art and better(art, best): best = art
            if best and min(best.width, best.height) >= cfg.min_art_size: break
        return best

    async def lookup_many(self, queries, on_result=None):
        sem = asyncio.Semaphore(self.cfg.concurrency)
        async def one(i, q):
            async with sem:
                r = await self.lookup(q)
                if on_result: on_result(i, r)
                return r
        return await asyncio.gather(*(one(i, q) for i, q in enumerate(queries)))

def _hint(c: Candidate) -> int:
    """Earliest non-compilation release year seen so far (9999 = none)."""
    ys = [r.year for r in c.releases if r.year and r.kind not in ("compilation", "dj-mix")
          and (r.status or "").lower() not in ("bootleg", "pseudo-release")]
    return min(ys) if ys else (c.year or 9999)

def _rank(c: Candidate):
    return (-c.score, _hint(c), c.first_release_date or "9999")

def _dedupe(cands):
    seen, out = set(), []
    for c in cands:
        k = (c.source, c.id)
        if k not in seen: seen.add(k); out.append(c)
    return out

def _equivalent(a: Candidate, b: Candidate) -> bool:
    """Two MusicBrainz recordings of the same song/version (common: unmerged duplicates)."""
    return (title_sim(a.base_title, b.base_title) >= 0.95 and artist_sim(a.artist, b.artist) >= 0.9
            and a.version.kind == b.version.kind and (a.year == b.year or b.year is None))
