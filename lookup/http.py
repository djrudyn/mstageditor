"""Async HTTP with per-service rate limiting, retries/back-off, timeouts and a local cache."""
from __future__ import annotations
import asyncio, hashlib, json, os, random, sqlite3, threading, time
from collections import Counter
from urllib.parse import urlencode, urlparse
import httpx

class LookupNetworkError(Exception): pass
class LookupAuthError(Exception): pass

HOST_KEYS = {"musicbrainz.org": "musicbrainz", "coverartarchive.org": "coverartarchive",
             "itunes.apple.com": "itunes", "api.acoustid.org": "acoustid", "ws.audioscrobbler.com": "lastfm", "api.discogs.com": "discogs"}

def host_key(url: str) -> str:
    h = urlparse(url).hostname or ""
    for k, v in HOST_KEYS.items():
        if h == k or h.endswith("." + k): return v
    return "images"

class RateLimiter:
    """Spaces request *starts* at least interval seconds apart, across all tasks and threads."""
    def __init__(self, interval: float):
        self.interval = interval; self._next = 0.0; self._lock = threading.Lock()
    async def wait(self):
        with self._lock:                               # reserve a slot, then sleep outside the lock
            now = time.monotonic(); start = max(now, self._next)
            self._next = start + self.interval
        if start > now: await asyncio.sleep(start - now)
    def penalize(self, seconds: float):
        with self._lock: self._next = max(self._next, time.monotonic() + seconds)

_LIMITERS: dict = {}  # shared by every HttpClient, so parallel jobs obey one limit

class Cache:
    def __init__(self, directory: str):
        os.makedirs(os.path.join(directory, "artwork"), exist_ok=True)
        self.dir = directory
        self.db = sqlite3.connect(os.path.join(directory, "http.sqlite"), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS http (key TEXT PRIMARY KEY, ts REAL, status INT, body BLOB)")
        self.db.commit()
    def get(self, key, ttl):
        row = self.db.execute("SELECT ts, status, body FROM http WHERE key=?", (key,)).fetchone()
        if not row: return None
        ts, status, body = row
        if status != 200: ttl = min(ttl, 7 * 86400)          # negative results expire sooner
        return (status, body) if time.time() - ts < ttl else None
    def put(self, key, status, body):
        self.db.execute("REPLACE INTO http VALUES (?,?,?,?)", (key, time.time(), status, body)); self.db.commit()
    def art_path(self, url):
        return os.path.join(self.dir, "artwork", hashlib.sha1(url.encode()).hexdigest())
    def close(self): self.db.close()

class HttpClient:
    def __init__(self, cfg, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg; self.cache = Cache(cfg.cache_dir); self.stats = Counter()
        self.client = httpx.AsyncClient(timeout=cfg.timeout, follow_redirects=True, transport=transport,
                                        headers={"User-Agent": cfg.user_agent, "Accept": "application/json"})

    def _limiter(self, key):
        interval = self.cfg.rate_intervals.get(key, 0.5)
        return _LIMITERS.setdefault((key, interval), RateLimiter(interval))

    def _backoff(self, attempt):
        return min(30.0, self.cfg.backoff_base * (2 ** attempt)) + random.random() * self.cfg.backoff_base * 0.3

    async def _request(self, url, params=None, headers=None):
        key = host_key(url); lim = self._limiter(key); last = None
        for attempt in range(self.cfg.retries + 1):
            await lim.wait(); self.stats["requests"] += 1
            try:
                r = await self.client.get(url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = f"{type(e).__name__}"; self.stats["retries"] += 1
                await asyncio.sleep(self._backoff(attempt)); continue
            if r.status_code in (429, 500, 502, 503, 504):
                ra = r.headers.get("Retry-After", "")
                delay = float(ra) if ra.replace(".", "", 1).isdigit() else self._backoff(attempt)
                lim.penalize(delay); self.stats["retries"] += 1; last = f"HTTP {r.status_code}"
                continue
            return r
        raise LookupNetworkError(f"{key}: gave up after {self.cfg.retries + 1} attempts ({last})")

    async def get_json(self, url, params=None, headers=None):
        ck = url + ("?" + urlencode(sorted(params.items())) if params else "")
        ttl = self.cfg.cache_ttl_days * 86400
        hit = self.cache.get(ck, ttl)
        if hit is not None:
            self.stats["cache_hits"] += 1
            return json.loads(hit[1]) if hit[0] == 200 else None
        r = await self._request(url, params, headers)
        if r.status_code == 200:
            data = json.loads(r.content)            # iTunes sends text/javascript, so parse ourselves
            self.cache.put(ck, 200, r.content); return data
        if host_key(url) == "acoustid" and r.status_code == 400:    # keep AcoustID's reason, don't cache it
            raise LookupAuthError("AcoustID: " + r.json().get("error", {}).get("message", "bad request"))
        if r.status_code in (401, 403): raise LookupAuthError(f"{host_key(url)}: HTTP {r.status_code} (check API token)")
        if r.status_code in (400, 404): self.cache.put(ck, r.status_code, b"")
        return None

    async def get_bytes(self, url):
        p = self.cache.art_path(url)
        if os.path.exists(p):
            self.stats["cache_hits"] += 1
            with open(p, "rb") as fh: return fh.read()
        r = await self._request(url)
        if r.status_code != 200 or not r.content: return None
        tmp = p + ".part"
        with open(tmp, "wb") as fh: fh.write(r.content)
        os.replace(tmp, p)
        return r.content

    async def aclose(self):
        await self.client.aclose(); self.cache.close()
