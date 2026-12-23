"""Online metadata lookup (MusicBrainz / Cover Art Archive / Discogs / iTunes)."""
from .config import LookupConfig
from .models import Query, Candidate, LookupResult, Artwork, Release, Version
from .normalize import build_query, parse_title, parse_filename
