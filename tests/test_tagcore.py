import os, shutil, subprocess, struct, zlib, pytest
from mutagen.id3 import ID3, TPE4, TIT1, TPUB, POPM
import tagcore as tc

def _png():
    raw = b"\x00\xff\x00\x00"
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + c(b"IDAT", zlib.compress(raw)) + c(b"IEND", b"")

CODECS = {".mp3": ["-c:a", "libmp3lame"], ".m4a": ["-c:a", "aac"], ".wma": ["-c:a", "wmav2"]}
@pytest.fixture(params=[".mp3", ".m4a", ".wma", "alac"])
def sample(request, tmp_path):
    ext = ".m4a" if request.param == "alac" else request.param
    codec = ["-c:a", "alac"] if request.param == "alac" else CODECS[ext]
    p = str(tmp_path / f"s{ext}")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=0.3", *codec, "-map_metadata", "-1", p], check=True)
    return p

VALS = dict(title="T", artist="Ar", album="Al", albumartist="AA", year="2021", tracknumber="3/10",
            genre="House", comment="c", remixer="Rmx", grouping="Grp", label="Lbl", bpm="124", key="8A", rating="4")

def test_roundtrip_and_status(sample):
    t = tc.load(sample); assert t.status == "loaded"          # blue
    t.tags.update(VALS); t.cover, t.cover_mime = _png(), "image/png"
    assert t.status == "modified"                              # red
    tc.save(t); assert t.status == "saved"                     # green
    r = tc.load(sample)
    assert r.tags == VALS and r.cover == _png()
    assert not [f for f in os.listdir(os.path.dirname(sample)) if f.startswith(".tagtmp")]

def test_revert_to_original_is_not_dirty(sample):
    t = tc.load(sample); t.tags["title"] = "x"; assert t.dirty
    t.tags["title"] = t.original["title"]; assert t.status == "loaded"

def test_reads_third_party_id3(tmp_path):
    p = str(tmp_path / "a.mp3")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=0.3", "-c:a", "libmp3lame", p], check=True)
    id3 = ID3(p)
    id3.add(TPE4(encoding=3, text=["DJ X"])); id3.add(TIT1(encoding=3, text=["Peak"]))
    id3.add(TPUB(encoding=3, text=["Defected"])); id3.add(POPM(email="foo@bar", rating=128)); id3.save()
    t = tc.load(p).tags
    assert (t["remixer"], t["grouping"], t["label"], t["rating"]) == ("DJ X", "Peak", "Defected", "3")

def test_labels():
    assert tc.LABELS["year"] == "Year" and tc.LABELS["albumartist"] == "Album Artist"
    assert tc.LABELS["tracknumber"] == "Track Number"
    assert "discnumber" not in tc.FIELDS and "disctotal" not in tc.FIELDS

def test_rename(sample):
    t = tc.load(sample); t.tags.update(VALS); tc.save(t)
    new = tc.rename(t, "%Track Number% - %Artist% - %Title%")
    assert os.path.basename(new) == "03 - Ar - T" + t.ext and os.path.exists(new)

def test_gui_colors(sample, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    import app
    QApplication.instance() or QApplication([])
    w = app.MainWindow(); w.load_paths([sample]); m = w.model
    ti = app.COLS.index("title")
    col = lambda: m.data(m.index(0, ti), Qt.ForegroundRole).color().name()
    assert col() == "#1e5bd8"
    m.setData(m.index(0, ti), "New"); assert col() == "#d32f2f"
    w.save(); assert col() == "#2e7d32"
    assert m.headerData(app.COLS.index("year"), Qt.Horizontal) == "Year"
