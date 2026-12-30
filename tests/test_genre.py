import genre

def test_mapping_scoring_and_conflicts(tmp_path):
    m = genre.mapping(str(tmp_path))
    top = genre.rank([("discogs", "Discogs", "Deep House"), ("recording", "MusicBrainz", "deep house"),
                      ("recording", "MusicBrainz", "electronic"), ("lastfm", "Last.fm", "seen live")], m)[0]
    assert top[1:] == ("House", "Deep House") and top[0] >= genre.HIGH
    assert genre.rank([("artist", "MusicBrainz", "trance")], m)[0][0] < genre.MEDIUM
    assert genre.rank([("discogs", "Discogs", "Tech House"), ("lastfm", "Last.fm", "Trance")], m)[0][0] < genre.MEDIUM
    assert genre.rank([("lastfm", "Last.fm", "Awesome")], m) == []

def test_duration_is_ignored():
    from lookup.config import LookupConfig
    from lookup.models import Candidate
    from lookup.normalize import build_query
    from lookup.scoring import score
    c = Candidate("musicbrainz", "1", "Artist", "Song", duration=190)
    score(build_query({"artist": "Artist", "title": "Song"}, "", 255), c, LookupConfig())
    assert c.score >= 90 and not any("duration" in f for f in c.flags)

def test_serato_palette():
    import serato_colors as c
    assert len(c.PALETTE) == 21 and len({p[1] for p in c.PALETTE}) == 21
    assert c.describe("#FF9999") == ("Red", "#993333")

def test_key_colours():
    from camelot import key_colour
    assert key_colour("") == "" and key_colour("junk") == ""
    assert key_colour("Am") == "#f754f0" and key_colour("C") == "#ab39a7" and key_colour("Abm") == "#65dd9a"
