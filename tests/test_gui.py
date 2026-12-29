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
    cfg = LookupConfig(cache_dir=str(tmp_path / "c"), backoff_base=0.01, rate_intervals={}, ignore_duration=False)
    net = FakeNet()
    w = app.MainWindow(cfg, lambda c: LookupService(c, httpx.MockTransport(net)))
    w.load_paths([p]); w.view.selectRow(0)
    return w, p

def test_lookup_apply_save_flow(win):
    w, p = win; m = w.model; t = m.tracks[0]
    col = lambda: m.data(m.index(0, app.COLS.index("title")), Qt.ForegroundRole).color().name()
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
    assert not os.path.exists(os.path.join(os.path.dirname(p), tc.BACKUP_DIR))   # backup option removed
    assert m.data(m.index(0, app.COLS.index("match"))) == "85% Medium"   # 1s test file vs 213s recording -> duration penalty

def test_serato_tab(win):
    w, p = win
    assert w.cue_tree.topLevelItemCount() == 1 and w.cue_tree.topLevelItem(0).text(3) == "Go"


# ---------------------------------------------------------------- new UI features
from PySide6.QtWidgets import QHeaderView
import textcase

def test_columns_movable_and_resizable(win):
    w, _ = win; hh = w.view.horizontalHeader()
    assert hh.sectionsMovable() and hh.sectionResizeMode(3) == QHeaderView.Interactive
    hh.moveSection(app.COLS.index("year"), 2)            # drag Year next to File
    assert hh.visualIndex(app.COLS.index("year")) == 2
    ch = w.cue_tree.header(); assert ch.sectionsMovable() and ch.sectionResizeMode(0) == QHeaderView.Interactive

def test_checkbox_column_and_targets(win):
    w, _ = win; m = w.model
    assert m.data(m.index(0, 0), Qt.CheckStateRole) == Qt.Unchecked
    m.setData(m.index(0, 0), Qt.Checked, Qt.CheckStateRole)
    assert m.checked_rows() == [0] and w.targets() == [0] and "1 checked" in w.count_label.text()
    w._header_clicked(0); assert m.checked_rows() == []    # header click toggles all (all were checked)
    w._header_clicked(0); assert m.checked_rows() == [0]

def test_save_with_open_cell_editor_turns_green(win):
    w, p = win; m = w.model; ti = app.COLS.index("title")
    w.show(); QApplication.processEvents()
    idx = m.index(0, ti); w.view.setCurrentIndex(idx); w.view.edit(idx); QApplication.processEvents()
    ed = QApplication.focusWidget(); ed.setText("Typed But Not Committed")
    w.save(); QApplication.processEvents()
    t = m.tracks[0]
    assert t.tags["title"] == "Typed But Not Committed" and t.status == "saved"
    assert tc.load(p).tags["title"] == "Typed But Not Committed"
    w.hide()

def test_unchanged_edit_does_not_turn_red(win):
    w, _ = win; m = w.model; ai = app.COLS.index("artist")
    m.setData(m.index(0, ai), m.tracks[0].tags["artist"]); assert m.tracks[0].status == "loaded"

def test_tags_apply_button_only_when_changed(win):
    w, _ = win
    assert w.tags_apply.isHidden()
    w.editors["genre"].setEditText("House"); assert not w.tags_apply.isHidden()
    w.editors["genre"].setEditText(w._tags_initial["genre"]); assert w.tags_apply.isHidden()
    w.editors["genre"].setEditText("House"); w.apply_batch()
    t = w.model.tracks[0]
    assert t.tags["genre"] == "House" and t.tags["title"] == "" and t.status == "modified"
    assert w.tags_apply.isHidden()

def test_serato_tab_edit_and_fit(win):
    w, p = win
    assert w.serato_apply.isHidden()
    w.serato_edit["bpm"].setText("126"); w._serato_form_changed()
    w.serato_edit["key"].setText("8A"); w._serato_form_changed()
    assert not w.serato_apply.isHidden()
    w.apply_serato(); w.save()
    from mutagen.id3 import ID3
    id3 = ID3(p)
    assert str(id3["TBPM"].text[0]) == "126" and str(id3["TKEY"].text[0]) == "8A"
    assert serato.read(p).cues[0].name == "Go"                 # cue points untouched
    assert w.cue_tree.height() < 200                            # fitted to 1 row, no big white space
    vis = w.cue_tree.viewport().height(); row = w.cue_tree.visualItemRect(w.cue_tree.topLevelItem(0)).height()
    assert vis >= row * w.cue_tree.topLevelItemCount()          # every row visible without scrolling

def test_case_fix(win):
    w, _ = win; t = w.model.tracks[0]
    t.tags.update(title="NEVER GONNA give you up (DJ x REMIX)", artist="rick astley")
    d = app.CaseFixDialog(w, [t]); assert d.rb_title.isChecked() and d.mode == "title"
    assert d.prev.rowCount() == 2
    textcase.fix_tracks([t], d.mode, d.fields)
    assert t.tags["title"] == "Never Gonna Give You Up (DJ x Remix)" and t.tags["artist"] == "Rick Astley"
    textcase.fix_tracks([t], "caps", ["artist"]); assert t.tags["artist"] == "RICK ASTLEY"

def test_rename_builder(win, tmp_path):
    w, p = win; t = w.model.tracks[0]
    t.tags.update(artist="Rick Astley", title="Never Gonna", tracknumber="1"); tc.save(t)
    app.settings().remove("rename")
    d = app.RenameDialog(w, [t])
    assert d.pattern_text() == app.DEFAULT_PATTERN
    d.pattern.set_tokens([])
    d.tags_palette.itemDoubleClicked.emit(d.tags_palette.item(app.RENAME_TAGS.index("artist")))
    d.sep_palette.itemDoubleClicked.emit(d.sep_palette.item(0))       # " - "
    d.tags_palette.itemDoubleClicked.emit(d.tags_palette.item(app.RENAME_TAGS.index("title")))
    assert d.tags_palette.count() == len(app.RENAME_TAGS)              # palette blocks are copied, not moved
    assert d.pattern_text() == "%Artist% - %Title%"
    assert d.prev.item(0, 1).text() == "Rick Astley - Never Gonna.mp3"
    d.save_preset(); assert d.presets.findData("%Artist% - %Title%") >= 0
    d.pattern.setCurrentRow(1); d.pattern.takeItem(1)                   # remove separator
    assert d.pattern_text() == "%Artist%%Title%"
    assert app.pattern_to_tokens("%Track Number%. %Title%") == [("tag", "tracknumber"), ("text", ". "), ("tag", "title")]


def test_rename_cue_in_gui(win):
    w, p = win; t = w.model.tracks[0]
    it = w.cue_tree.topLevelItem(0)
    assert it.flags() & Qt.ItemIsEditable and "Double-click" in w.cue_hint.text()
    it.setText(3, "Vocal In")                               # what an in-place edit does
    assert t.cue_renames == {0: "Vocal In"} and t.status == "modified"
    assert w.cue_tree.topLevelItem(0).text(3) == "Vocal In"
    w.cue_tree.topLevelItem(0).setText(3, "Go"); assert t.cue_renames == {} and t.status == "loaded"   # back to original
    w.cue_tree.topLevelItem(0).setText(3, "Vocal In"); w.save()
    assert t.status == "saved" and serato.read(p).cues[0].name == "Vocal In"
    w.cue_tree.topLevelItem(0).setText(3, "Again"); w.revert()
    assert t.cue_renames == {} and t.status == "saved"

def test_apply_only_ticked_fields(tmp_path):
    from PySide6.QtWidgets import QApplication
    import types, app, tagcore as tc
    QApplication.instance() or QApplication([])
    w = app.MainWindow(); t = tc.Track(str(tmp_path / "a.mp3"))
    t.tags = {"artist": "Old", "title": "Old"}; t.original = dict(t.tags); w.model.add([t])
    t.proposal = {"artist": "New", "title": "New", "_cand": types.SimpleNamespace(score=99)}
    t.proposal_art = types.SimpleNamespace(data=b"x", mime="image/png")
    w.use["title"].setChecked(False); w.use["artwork"].setChecked(False)
    w.targets = lambda: [0]; w.on_select = lambda: None; w.apply_metadata()
    assert (t.tags["artist"], t.tags["title"], t.cover) == ("New", "Old", None)
