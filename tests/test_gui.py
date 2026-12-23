import os, subprocess, httpx, pytest
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from mutagen.id3 import ID3, GEOB
import app, serato, tagcore as tc
from lookup import LookupConfig
from lookup.service import LookupService
from test_lookup import FakeNet

@pytest.fixture
def win(tmp_path):
    QApplication.instance() or QApplication([])
    p = str(tmp_path / "Rick Astley - Never Gonna Give You Up.mp3")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame", p], check=True)
    id3 = ID3(p); id3.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers2",
                               data=serato.build_markers2(cues=[(0, 1000, "cc0000", "Go")]))); id3.save()
    cfg = LookupConfig(cache_dir=str(tmp_path / "c"), backoff_base=0.01, rate_intervals={})
    net = FakeNet()
    w = app.MainWindow(cfg, lambda c: LookupService(c, httpx.MockTransport(net)))
    w.load_paths([p]); w.view.selectRow(0)
    return w, p

def test_lookup_apply_save_flow(win):
    w, p = win; m = w.model; t = m.tracks[0]
    col = lambda: m.data(m.index(0, 1), Qt.ForegroundRole).color().name()
    assert col() == "#1e5bd8"
    w.do_lookup(); w.workers[0].wait(); QApplication.processEvents()
    assert t.lookup.best.year == 1987 and t.proposal_art.width == 1200
    assert col() == "#1e5bd8"                       # lookup alone changes nothing
    assert w.prop["year"].text() == "1987"
    w.prop["album"].setText("My Edit"); w._proposal_edited("album", "My Edit")   # user edits before applying
    w.apply_metadata()
    assert t.tags["year"] == "1987" and t.tags["album"] == "My Edit" and col() == "#d32f2f"
    assert not ID3(p).getall("APIC")                # still not written
    w.save(); assert col() == "#2e7d32"
    id3 = ID3(p)
    assert str(id3["TDRC"].text[0]) == "1987" and id3.getall("APIC") and id3.getall("GEOB")
    assert os.path.isdir(os.path.join(os.path.dirname(p), tc.BACKUP_DIR))
    assert m.data(m.index(0, len(app.COLS) - 1)) == "85% Medium"   # 1s test file vs 213s recording -> duration penalty

def test_serato_tab(win):
    w, p = win
    assert w.cue_tree.topLevelItemCount() == 1 and w.cue_tree.topLevelItem(0).text(3) == "Go"
