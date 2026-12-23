from __future__ import annotations
from dataclasses import dataclass, field

KIND_LABELS = {"unknown": "", "original": "Original", "remaster": "Remaster", "radio": "Radio Edit",
               "extended": "Extended Mix", "club": "Club Mix", "remix": "Remix", "live": "Live",
               "dub": "Dub", "instrumental": "Instrumental", "acoustic": "Acoustic", "demo": "Demo"}

@dataclass
class Version:
    kind: str = "unknown"
    remixer: str = ""
    raw: str = ""
    @property
    def label(self) -> str:
        if self.kind == "remix" and self.remixer: return f"{self.remixer} Remix"
        return KIND_LABELS.get(self.kind, self.kind)

@dataclass
class Query:
    artist: str = ""
    title: str = ""
    album: str = ""
    duration: float | None = None
    isrc: str = ""
    mbid: str = ""
    version: Version = field(default_factory=Version)
    base_title: str = ""
    featured: list = field(default_factory=list)
    from_filename: bool = False

@dataclass
class Release:
    id: str
    title: str = ""
    date: str = ""
    status: str = ""
    rg_id: str = ""
    primary: str = ""
    secondary: list = field(default_factory=list)
    country: str = ""
    kind: str = ""                 # single / album / ep / other / compilation / dj-mix
    tags: list = field(default_factory=list)   # live, remix, soundtrack, reissue, remaster
    @property
    def year(self) -> int | None:
        return int(self.date[:4]) if self.date[:4].isdigit() else None
    def describe(self) -> str:
        bits = [self.kind or "release"] + self.tags
        return f"{self.year or '????'} {self.title} [{', '.join(bits)}]"

@dataclass
class Artwork:
    data: bytes
    mime: str
    width: int
    height: int
    source: str
    url: str = ""
    priority: int = 9
    @property
    def size_label(self): return f"{self.width}×{self.height}"

@dataclass
class Candidate:
    source: str                     # musicbrainz / discogs / itunes
    id: str
    artist: str
    title: str
    album: str = ""
    year: int | None = None         # ORIGINAL release year (None = unknown)
    year_kind: str = "Unknown"
    year_notes: list = field(default_factory=list)
    release_year: int | None = None # year of the specific release shown in "album"
    duration: float | None = None
    version: Version = field(default_factory=Version)
    base_title: str = ""
    isrcs: list = field(default_factory=list)
    releases: list = field(default_factory=list)
    first_release_date: str = ""
    artwork_urls: list = field(default_factory=list)   # [(label, url)] for non-CAA sources
    score: float = 0.0
    breakdown: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)
    enriched: bool = False
    partial: bool = False
    @property
    def year_text(self): return str(self.year) if self.year else "Unknown"

@dataclass
class LookupResult:
    query: Query
    candidates: list = field(default_factory=list)
    best: Candidate | None = None
    confidence: str = "manual"      # high / medium / manual
    auto_selected: bool = False
    artwork: Artwork | None = None
    error: str = ""
    @property
    def summary(self) -> str:
        if self.error: return "Error"
        if not self.best: return "No match"
        return f"{self.best.score:.0f}% {self.confidence.capitalize()}"
