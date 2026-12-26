from __future__ import annotations
from version import VERSION
import json, os, sys
from dataclasses import dataclass, field, asdict

def _default_dir(kind):
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Caches" if kind == "cache" else "Application Support", "Tagger")
    return os.path.join(home, ".cache" if kind == "cache" else ".config", "tagger")

CONFIG_PATH = os.path.join(_default_dir("config"), "lookup.json")

@dataclass
class LookupConfig:
    # confidence thresholds (percent)
    high_threshold: float = 90.0
    medium_threshold: float = 75.0
    ambiguity_margin: float = 5.0     # top match must beat #2 by this much to auto-select
    mismatch_cap: float = 70.0        # max score when remix/extended/live version differs
    weights: dict = field(default_factory=lambda: {"title": 40, "artist": 30, "version": 15,
                                                    "duration": 15, "album": 5})
    ignore_duration: bool = True     # DJ edits differ in length from the release
    duration_full_tol: float = 3.0    # seconds: full duration score
    duration_zero_tol: float = 20.0   # seconds: zero duration score
    enrich_top: int = 3               # full MusicBrainz lookups for the N best search hits
    sibling_lookups: int = 5          # equivalent recordings checked when year is unknown
    max_release_pages: int = 3        # x100 releases browsed per recording
    min_art_size: int = 600
    max_art_sources: int = 6
    fetch_art_with_lookup: bool = True
    # network
    timeout: float = 12.0
    retries: int = 4
    backoff_base: float = 1.5
    rate_intervals: dict = field(default_factory=lambda: {"musicbrainz": 1.1, "acoustid": 0.34, "lastfm": 0.25, "coverartarchive": 0.2,
                                                           "itunes": 3.0, "discogs": 1.1, "images": 0.1})
    concurrency: int = 4
    user_agent: str = f"MSTagEditor/{VERSION} ( https://github.com/djrudyn/mstageditor )"
    discogs_token: str = ""
    use_discogs: bool = True
    use_itunes: bool = True
    cache_dir: str = field(default_factory=lambda: _default_dir("cache"))
    cache_ttl_days: float = 30.0

    def validate(self):
        if not (0 <= self.medium_threshold <= self.high_threshold <= 100):
            raise ValueError("thresholds must satisfy 0 <= medium <= high <= 100")
        if self.mismatch_cap >= self.medium_threshold:
            raise ValueError("mismatch_cap must be below medium_threshold so version mismatches need review")
        return self

    def label(self, score: float) -> str:
        if score >= self.high_threshold: return "high"
        if score >= self.medium_threshold: return "medium"
        return "manual"

    @classmethod
    def load(cls, path: str | None = None) -> "LookupConfig":
        cfg = cls(); path = path or CONFIG_PATH
        if os.path.exists(path):
            with open(path) as f: data = json.load(f)
            for k, v in data.items():
                if hasattr(cfg, k): setattr(cfg, k, v)
        cfg.discogs_token = os.environ.get("DISCOGS_TOKEN", cfg.discogs_token)
        return cfg.validate()

    def save(self, path: str | None = None):
        path = path or CONFIG_PATH; os.makedirs(os.path.dirname(path), exist_ok=True)
        d = asdict(self); d.pop("discogs_token", None)    # keep secrets out of the file
        with open(path, "w") as f: json.dump(d, f, indent=2)
