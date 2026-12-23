import os, subprocess, struct
from mutagen.id3 import ID3, GEOB, TIT1, TPE4, TPUB, TBPM, TKEY
import serato, tagcore as tc

def mp3(tmp_path, name="s.mp3"):
    p = str(tmp_path / name)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=0.5", "-c:a", "libmp3lame", p], check=True)
    return p

def u7(v): return bytes([(v >> 21) & 0x7F, (v >> 14) & 0x7F, (v >> 7) & 0x7F, v & 0x7F])

def legacy(cues):
    out = b"\x02\x05" + struct.pack(">I", 14)
    for i in range(14):
        if i < 5 and i in cues:
            out += b"\x00" + u7(cues[i]) + b"\x7f" + b"\x7f" * 4 + b"\x00" * 6 + u7(0xCC0000) + b"\x01\x00"
        else:
            out += b"\x7f" + b"\x7f" * 4 + b"\x7f" + b"\x7f" * 4 + b"\x00" * 6 + u7(0) + (b"\x00" if i < 5 else b"\x03") [:1] + b"\x00"
    return out + u7(0x99FF99)

def serato_file(tmp_path):
    p = mp3(tmp_path); id3 = ID3(p)
    m2 = serato.build_markers2(cues=[(0, 1234, "cc0000", "Intro"), (3, 65432, "00cc00", "Drop")],
                               loops=[(0, 10000, 18000, "8 bars")], color="ff99ff", bpm_lock=True)
    id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2", data=m2))
    id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato BeatGrid", data=b"\x01\x00opaque"))
    id3.add(TIT1(encoding=3, text=["Peak Time"])); id3.add(TPE4(encoding=3, text=["Stonebridge"]))
    id3.add(TPUB(encoding=3, text=["Defected"])); id3.add(TBPM(encoding=3, text=["124"])); id3.add(TKEY(encoding=3, text=["8A"]))
    id3.save(v2_version=4)
    return p

def test_markers2(tmp_path):
    d = serato.read(serato_file(tmp_path))
    assert d.source == "Serato Markers2" and d.has_serato
    assert [(c.index, c.position_ms, c.color, c.name) for c in d.cues] == [(0, 1234, "#cc0000", "Intro"), (3, 65432, "#00cc00", "Drop")]
    assert d.cues[1].time == "01:05.432"
    assert (d.loops[0].start_ms, d.loops[0].end_ms, d.loops[0].name) == (10000, 18000, "8 bars")
    assert d.track_color == "#ff99ff" and d.bpm_lock is True
    assert (d.grouping, d.remixer, d.label, d.bpm, d.key) == ("Peak Time", "Stonebridge", "Defected", "124", "8A")
    assert not d.warnings

def test_remixer_grouping_visible_in_tag_table(tmp_path):
    t = tc.load(serato_file(tmp_path)).tags
    assert t["remixer"] == "Stonebridge" and t["grouping"] == "Peak Time" and t["label"] == "Defected"

def test_legacy_markers(tmp_path):
    p = mp3(tmp_path); id3 = ID3(p)
    id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers_", data=legacy({0: 500, 2: 90000})))
    id3.save()
    d = serato.read(p)
    assert [(c.index, c.position_ms) for c in d.cues] == [(0, 500), (2, 90000)] and d.source == "Serato Markers_"

def test_no_serato(tmp_path):
    d = serato.read(mp3(tmp_path)); assert not d.has_serato and d.cues == []

def test_garbage_does_not_crash(tmp_path):
    p = mp3(tmp_path); id3 = ID3(p)
    id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2", data=b"\x01\x01!!!not base64"))
    id3.save(); d = serato.read(p); assert d.cues == [] and d.warnings

def test_save_preserves_serato_and_unrelated_frames(tmp_path):
    p = serato_file(tmp_path)
    before = {g.desc: g.data for g in ID3(p).getall("GEOB")}
    t = tc.load(p); t.tags["title"] = "New Title"; t.tags["year"] = "1992"
    tc.save(t, make_backup=True)
    id3 = ID3(p)
    assert {g.desc: g.data for g in id3.getall("GEOB")} == before      # cue points byte-identical
    assert id3.version[1] == 4 and str(id3["TDRC"].text[0]) == "1992"  # v2.4 kept -> TDRC
    assert str(id3["TBPM"].text[0]) == "124" and str(id3["TKEY"].text[0]) == "8A"
    bdir = os.path.join(os.path.dirname(p), tc.BACKUP_DIR); baks = os.listdir(bdir)
    assert len(baks) == 1 and "TIT2" not in ID3(os.path.join(bdir, baks[0]))
    assert len(serato.read(p).cues) == 2

def test_v23_file_gets_tyer(tmp_path):
    p = mp3(tmp_path); ID3(p).save(v2_version=3)
    t = tc.load(p); t.tags["year"] = "1987"; tc.save(t)
    raw = open(p, "rb").read(200)
    assert raw[3] == 3 and b"TYER" in raw and b"TDRC" not in raw

def test_unknown_year_not_written(tmp_path):
    p = mp3(tmp_path); t = tc.load(p); t.tags["year"] = "Unknown"; tc.save(t)
    assert tc.load(p).tags["year"] == ""


# ---------------------------------------------------------------- cue renaming
import pytest

def test_rename_cue_preserves_everything_else(tmp_path):
    p = serato_file(tmp_path)
    old = ID3(p); before = {g.desc: g.data for g in old.getall("GEOB")}
    legacy_like = serato.read(p)
    t = tc.load(p); t.cue_renames = {3: "Big Drop ✨"}
    assert t.status == "modified"
    tc.save(t)
    assert t.status == "saved" and t.cue_renames == {}
    d = serato.read(p)
    assert [(c.index, c.position_ms, c.color, c.name) for c in d.cues] == [(0, 1234, "#cc0000", "Intro"), (3, 65432, "#00cc00", "Big Drop ✨")]
    assert d.loops == legacy_like.loops and d.track_color == legacy_like.track_color and d.bpm_lock == legacy_like.bpm_lock
    after = {g.desc: g.data for g in ID3(p).getall("GEOB")}
    assert after["Serato BeatGrid"] == before["Serato BeatGrid"]
    assert len(after["Serato Markers2"]) == len(before["Serato Markers2"])
    assert tc.load(p).tags == t.tags and ID3(p).version[1] == 4
    assert os.listdir(os.path.join(os.path.dirname(p), tc.BACKUP_DIR))            # original kept

def test_rename_only_changes_name_bytes():
    d = serato.build_markers2(cues=[(0, 1, "cc0000", "A"), (1, 2, "00cc00", "B")], loops=[(0, 5, 9, "L")])
    new = serato.rename_cues_payload(d, {1: "Bee"})
    e1, t1, _ = serato._m2_split(d); e2, t2, _ = serato._m2_split(new)
    assert t1 == t2 and [n for n, _ in e1] == [n for n, _ in e2]
    for (n, b1), (_, b2) in zip(e1, e2):
        if n == "CUE" and b1[1] == 1: assert b2[:12] == b1[:12] and b2[12:] == b"Bee\x00"
        else: assert b1 == b2
    assert serato.rename_cues_payload(d, {}) == d                                      # no-op is byte-identical

def test_unreproducible_encoding_refuses_and_leaves_file(tmp_path):
    p = mp3(tmp_path); id3 = ID3(p)
    good = serato.build_markers2(cues=[(i, 1000 * i, "cc0000", "X") for i in range(4)])
    text = good[2:].split(b"\x00", 1)[0]
    assert b"\n" in text
    text = text.replace(b"\n", b"\r\n")                                                     # unusual line endings
    odd = (b"\x01\x01" + text).ljust(470, b"\x00")
    id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2", data=odd)); id3.save()
    assert serato.read(p).cues[0].name == "X"                                          # still readable
    ok, why = serato.can_rename(p); assert not ok and "renaming disabled" in why
    raw_before = open(p, "rb").read()
    t = tc.load(p); t.cue_renames = {0: "Y"}
    with pytest.raises(serato.SeratoWriteError): tc.save(t)
    assert open(p, "rb").read() == raw_before and t.status == "modified"
    assert not [f for f in os.listdir(tmp_path) if f.startswith(".tagtmp")]

def test_missing_cue_slot_errors(tmp_path):
    d = serato.build_markers2(cues=[(0, 1, "cc0000", "A")])
    with pytest.raises(serato.SeratoWriteError): serato.rename_cues_payload(d, {5: "nope"})

def test_clean_cue_name():
    assert serato.clean_cue_name("  Drop\n\t ") == "Drop"
    assert len(serato.clean_cue_name("x" * 200).encode()) == serato.MAX_CUE_NAME

def test_rename_longer_name_grows_frame():
    d = serato.build_markers2(cues=[(i, i * 1000, "cc0000", "c") for i in range(8)])
    new = serato.rename_cues_payload(d, {i: "A much longer cue name " + str(i) for i in range(8)})
    o = serato.SeratoData(); serato.parse_markers2(new, o)
    assert [c.name for c in o.cues] == ["A much longer cue name " + str(i) for i in range(8)] and not o.warnings
