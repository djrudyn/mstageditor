"""Release classification, ORIGINAL-year determination and artwork source priority."""
from __future__ import annotations
import re
from .models import Candidate, Release

BAD_STATUS = {"bootleg", "pseudo-release", "withdrawn", "cancelled"}
REISSUE_RE = re.compile(r"remaster|deluxe|anniversary|expanded|reissue|legacy edition|special edition", re.I)
COMP_TITLE_RE = re.compile(r"greatest hits|best of|the very best|collection|anthology|essential|hits\b|\bgold\b|now that'?s what|ministry of sound|classics|decades|retrospective|singles\b", re.I)

def classify(releases: list[Release]) -> list[Release]:
    earliest_in_rg = {}
    for r in releases:
        sec = {s.lower() for s in r.secondary}
        if "compilation" in sec: r.kind = "compilation"
        elif "dj-mix" in sec or "mixtape/street" in sec: r.kind = "dj-mix"
        else: r.kind = {"single": "single", "album": "album", "ep": "ep"}.get((r.primary or "").lower(), "other")
        r.tags = [t for t in ("live", "remix", "soundtrack", "demo") if t in sec]
        if r.year and r.rg_id:
            earliest_in_rg[r.rg_id] = min(earliest_in_rg.get(r.rg_id, 9999), r.year)
    for r in releases:
        if r.year and r.rg_id and r.year > earliest_in_rg.get(r.rg_id, 9999): r.tags.append("reissue")
        if REISSUE_RE.search(r.title or "") and "reissue" not in r.tags: r.tags.append("remaster/reissue")
    return releases

def usable(rels): return [r for r in rels if (r.status or "").lower() not in BAD_STATUS]

KIND_TEXT = {"single": "Original single release", "album": "Original album release",
             "ep": "Original EP release", "other": "Original release"}

def compute_original_year(c: Candidate) -> Candidate:
    """Earliest dated, non-compilation, non-DJ-mix release of THIS recording.
    Remixes/live versions are separate MusicBrainz recordings, so this naturally yields the
    remix's (or live performance's) own year rather than the original song's."""
    classify(c.releases)
    dated = [r for r in usable(c.releases) if r.year]
    primary = [r for r in dated if r.kind not in ("compilation", "dj-mix")]
    notes = []
    if primary:
        first = min(primary, key=lambda r: (r.date, r.kind != "single"))
        c.year = first.year
        txt = KIND_TEXT.get(first.kind, "Original release")
        if "live" in first.tags: txt = f"Live recording ({first.kind} release)"
        elif "soundtrack" in first.tags: txt = "Original soundtrack release"
        if c.version.kind == "remix": txt = f"Remix – first released on {first.kind}"
        elif c.version.kind == "live": txt = f"Live recording – first released on {first.kind}"
        c.year_kind = txt
        notes.append(f"First release: {first.describe()}")
        earlier_comp = [r for r in dated if r.kind in ("compilation", "dj-mix") and r.year < first.year]
        if earlier_comp:
            notes.append(f"Note: appears on a compilation dated {min(r.year for r in earlier_comp)} – earlier than any "
                         "single/album; verify")
        later = sorted({(r.year, r.kind) for r in dated if r.year > first.year})
        if later:
            comp = sum(1 for _, k in later if k in ("compilation", "dj-mix"))
            notes.append(f"Ignored {len(later)} later release-year(s) ({comp} compilation/DJ-mix, rest reissues/remasters)")
    else:
        c.year, c.year_kind = None, "Unknown"
        if dated:
            notes.append(f"Only found on compilations / DJ mixes (earliest {min(r.year for r in dated)}) – "
                         "original year not established")
        else:
            notes.append("No dated releases found")
    fr = c.first_release_date[:4]
    if c.year and fr.isdigit() and int(fr) < c.year:
        notes.append(f"MusicBrainz first-release-date is {fr}, earlier than any checked non-compilation release")
    if c.releases and not c.enriched: notes.append("Based on search data only (not fully verified)")
    c.year_notes = notes
    if primary:
        first = min(primary, key=lambda r: r.date)
        c.album, c.release_year = first.title, first.year
    elif dated:
        first = min(dated, key=lambda r: r.date); c.album, c.release_year = first.title, first.year
    return c

def artwork_plan(c: Candidate):
    """Priority list of (priority, label, Release) for Cover Art Archive lookups."""
    rels = usable(c.releases)
    by_year = lambda r: (r.year != c.year, "reissue" in r.tags or "remaster/reissue" in r.tags, r.date or "9999")
    tiers = [
        (1, "original single", [r for r in rels if r.kind == "single"]),
        (2, "original studio album", [r for r in rels if r.kind == "album" and not set(r.tags) & {"live", "soundtrack", "remix"}]),
        (3, "other release of this recording", [r for r in rels if r.kind in ("ep", "other", "album")]),
        (5, "compilation", [r for r in rels if r.kind in ("compilation", "dj-mix")]),
    ]
    seen, plan = set(), []
    for prio, label, rs in tiers:
        for r in sorted(rs, key=by_year):
            if r.rg_id in seen and r.rg_id: continue
            seen.add(r.rg_id); plan.append((prio, label, r))
    return plan
