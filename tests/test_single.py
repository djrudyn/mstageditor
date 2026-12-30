import types
from PySide6.QtWidgets import QApplication
import app, tagcore as tc

def test_apply_and_save_only_the_current_track(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    w = app.MainWindow(); ts = []
    for n in "ab":
        t = tc.Track(str(tmp_path / f"{n}.mp3")); t.tags = {"artist": "Old"}; t.original = dict(t.tags); ts.append(t)
    w.model.add(ts); w.view.selectAll(); first = w.current()
    first.proposal = {"_cand": types.SimpleNamespace(score=44)}       # a weak match, edited by hand
    w.prop["artist"].setText("Typed")
    saved = []; monkeypatch.setattr(app.tc, "save", saved.append)
    monkeypatch.setattr(app.QMessageBox, "warning", lambda *a: None)     # the fake save leaves it unsaved
    w.apply_current()
    assert [t.tags["artist"] for t in ts] == ["Typed", "Old"]
    ts[1].tags["artist"] = "Other"
    w.save_current()
    assert saved == [first]
