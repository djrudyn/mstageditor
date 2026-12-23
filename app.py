"""PySide6 GUI for the tag editor."""
import asyncio, os, sys
from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, QThread, Signal
from PySide6.QtGui import QColor, QPixmap, QAction, QBrush
from PySide6.QtWidgets import (QApplication, QMainWindow, QTableView, QFileDialog, QWidget,
    QFormLayout, QLineEdit, QComboBox, QPushButton, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout,
    QSplitter, QMessageBox, QInputDialog, QAbstractItemView, QToolBar, QTabWidget, QCheckBox,
    QPlainTextEdit, QDialog, QTableWidget, QTableWidgetItem, QDialogButtonBox, QTreeWidget, QTreeWidgetItem,
    QHeaderView)
import tagcore as tc
import serato
from lookup import LookupConfig, build_query
from lookup.models import Artwork

STATUS_COLORS = {"loaded": QColor("#1e5bd8"),    # blue  - loaded, nothing to save
                 "modified": QColor("#d32f2f"),  # red   - unsaved edits
                 "saved": QColor("#2e7d32")}     # green - saved successfully
CONF_COLORS = {"high": "#2e7d32", "medium": "#e09100", "manual": "#d32f2f"}
KEEP = "<keep>"
COLS = ["file"] + tc.FIELDS + ["match"]

def default_service_factory(cfg):
    from lookup.service import LookupService
    return LookupService(cfg)

class TrackModel(QAbstractTableModel):
    def __init__(self):
        super().__init__(); self.tracks = []
    def rowCount(self, p=QModelIndex()): return len(self.tracks)
    def columnCount(self, p=QModelIndex()): return len(COLS)
    def headerData(self, s, o, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and o == Qt.Horizontal:
            return {"file": "File", "match": "Match"}.get(COLS[s]) or tc.LABELS[COLS[s]]
    def data(self, idx, role=Qt.DisplayRole):
        t = self.tracks[idx.row()]; c = COLS[idx.column()]
        if role in (Qt.DisplayRole, Qt.EditRole):
            if c == "file": return os.path.basename(t.path)
            if c == "match": return t.lookup.summary if t.lookup else ""
            v = t.tags.get(c, "")
            if c == "rating" and role == Qt.DisplayRole and v: return "★" * int(v)
            return v
        if role == Qt.ForegroundRole: return QBrush(STATUS_COLORS[t.status])
    def flags(self, idx):
        f = super().flags(idx)
        return f | Qt.ItemIsEditable if COLS[idx.column()] not in ("file", "match") else f
    def setData(self, idx, value, role=Qt.EditRole):
        if role != Qt.EditRole: return False
        self.set_field([idx.row()], COLS[idx.column()], str(value)); return True
    def set_field(self, rows, key, value):
        for r in rows: self.tracks[r].tags[key] = value
        self.refresh_rows(rows)
    def refresh_rows(self, rows):
        for r in rows:
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLS) - 1))
    def add(self, tracks):
        known = {t.path for t in self.tracks}
        tracks = [t for t in tracks if t.path not in known]
        if not tracks: return
        self.beginInsertRows(QModelIndex(), len(self.tracks), len(self.tracks) + len(tracks) - 1)
        self.tracks += tracks; self.endInsertRows()

class LookupWorker(QThread):
    """Runs async lookups on its own event loop so the UI never blocks."""
    result = Signal(object, object)      # Track, LookupResult | Artwork | Exception
    finished_all = Signal()
    def __init__(self, factory, cfg, jobs, mode):
        super().__init__(); self.factory, self.cfg, self.jobs, self.mode = factory, cfg, jobs, mode
    def run(self):
        async def main():
            async with self.factory(self.cfg) as svc:
                sem = asyncio.Semaphore(self.cfg.concurrency)
                async def one(track, payload):
                    async with sem:
                        try:
                            r = await (svc.lookup(payload) if self.mode == "meta" else svc.find_artwork(*payload))
                        except Exception as e: r = e
                        self.result.emit(track, r)
                await asyncio.gather(*(one(t, p) for t, p in self.jobs))
        asyncio.run(main()); self.finished_all.emit()

class AlternativesDialog(QDialog):
    def __init__(self, parent, result):
        super().__init__(parent); self.setWindowTitle("Alternative matches"); self.resize(1000, 420)
        self.cands = result.candidates; self.choice = None
        lay = QVBoxLayout(self)
        q = result.query
        lay.addWidget(QLabel(f"File: <b>{q.artist}</b> – <b>{q.title}</b>" + (f" ({q.duration:.0f}s)" if q.duration else "")))
        tw = QTableWidget(len(self.cands), 9); self.tw = tw
        tw.setHorizontalHeaderLabels(["Score", "Source", "Artist", "Title", "Version", "Album / release", "Orig. Year", "Length", "Warnings"])
        for i, c in enumerate(self.cands):
            vals = [f"{c.score:.0f}%", c.source, c.artist, c.title, c.version.label, c.album, c.year_text,
                    f"{c.duration:.0f}s" if c.duration else "", "; ".join(c.flags)]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j == 0: it.setForeground(QBrush(QColor(CONF_COLORS[parent.cfg.label(c.score)])))
                tw.setItem(i, j, it)
        tw.setSelectionBehavior(QAbstractItemView.SelectRows); tw.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tw.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        tw.doubleClicked.connect(self.accept); lay.addWidget(tw)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Use selected match")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)
        if self.cands: tw.selectRow(0)
    def accept(self):
        r = self.tw.currentRow(); self.choice = self.cands[r] if 0 <= r < len(self.cands) else None
        super().accept()

class MainWindow(QMainWindow):
    def __init__(self, cfg=None, service_factory=default_service_factory):
        super().__init__(); self.setWindowTitle("Tagger"); self.resize(1400, 760)
        try: self.cfg = cfg or LookupConfig.load()
        except Exception: self.cfg = LookupConfig()
        self.service_factory = service_factory; self.workers = []
        self.model = TrackModel()
        self.view = QTableView(); self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.selectionModel().selectionChanged.connect(self.on_select)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._tags_tab(), "Tags")
        self.tabs.addTab(self._lookup_tab(), "Lookup")
        self.tabs.addTab(self._serato_tab(), "Serato")
        side = QWidget(); sl = QVBoxLayout(side); sl.addWidget(self.tabs)
        legend = QLabel('<span style="color:#1e5bd8">■ loaded</span>  <span style="color:#d32f2f">■ modified</span>  '
                        '<span style="color:#2e7d32">■ saved</span>')
        self.backup_cb = QCheckBox("Back up originals before saving"); self.backup_cb.setChecked(True)
        sl.addWidget(self.backup_cb); sl.addWidget(legend)
        split = QSplitter(); split.addWidget(self.view); split.addWidget(side)
        split.setStretchFactor(0, 3); self.setCentralWidget(split)
        tb = QToolBar(); self.addToolBar(tb)
        for name, fn, key in [("Add Files…", self.add_files, "Ctrl+O"), ("Add Folder…", self.add_folder, "Ctrl+Shift+O"),
                              ("Save", self.save, "Ctrl+S"), ("Rename from Tags…", self.rename, "Ctrl+R"),
                              ("Revert", self.revert, None), ("Clear List", self.clear, None)]:
            a = QAction(name, self); a.triggered.connect(fn)
            if key: a.setShortcut(key)
            tb.addAction(a)
        self.setAcceptDrops(True); self.statusBar().showMessage("Drop files or folders here")

    # ---- panels
    def _tags_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); form = QFormLayout(); self.editors = {}
        for k in tc.FIELDS:
            e = QComboBox()
            if k == "rating": e.addItems(["", KEEP, "0", "1", "2", "3", "4", "5"])
            else: e.setEditable(True)
            self.editors[k] = e; form.addRow(tc.LABELS[k], e)
        lay.addLayout(form)
        b = QPushButton("Apply to selection"); b.clicked.connect(self.apply_batch); lay.addWidget(b)
        self.cover = QLabel("No cover"); self.cover.setFixedSize(200, 200)
        self.cover.setAlignment(Qt.AlignCenter); self.cover.setStyleSheet("border:1px solid #999"); lay.addWidget(self.cover)
        row = QHBoxLayout()
        b1 = QPushButton("Set cover…"); b1.clicked.connect(self.set_cover)
        b2 = QPushButton("Remove cover"); b2.clicked.connect(self.remove_cover)
        row.addWidget(b1); row.addWidget(b2); lay.addLayout(row); lay.addStretch()
        return w

    def _lookup_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); g = QGridLayout()
        self.btn = {}
        for i, (name, fn) in enumerate([("Lookup Metadata", self.do_lookup), ("Find Album Artwork", self.do_artwork),
                                        ("View Alternative Matches", self.view_alternatives),
                                        ("Apply Metadata", self.apply_metadata), ("Save Changes", self.save)]):
            b = QPushButton(name); b.clicked.connect(fn); self.btn[name] = b; g.addWidget(b, i // 2, i % 2)
        lay.addLayout(g)
        self.conf_label = QLabel("Select tracks and click Lookup Metadata"); self.conf_label.setWordWrap(True)
        lay.addWidget(self.conf_label)
        form = QFormLayout(); self.prop = {}
        for k, lbl in [("artist", "Artist"), ("title", "Title"), ("album", "Album"), ("year", "Original Year")]:
            e = QLineEdit(); e.textEdited.connect(lambda v, k=k: self._proposal_edited(k, v))
            self.prop[k] = e; form.addRow(lbl, e)
        self.year_kind = QLabel(""); self.year_kind.setWordWrap(True); form.addRow("Year type", self.year_kind)
        lay.addLayout(form)
        self.notes = QPlainTextEdit(); self.notes.setReadOnly(True); self.notes.setMaximumHeight(110); lay.addWidget(self.notes)
        self.found_art = QLabel("No artwork found"); self.found_art.setFixedSize(200, 200)
        self.found_art.setAlignment(Qt.AlignCenter); self.found_art.setStyleSheet("border:1px solid #999")
        lay.addWidget(self.found_art)
        self.art_info = QLabel(""); self.art_info.setWordWrap(True); lay.addWidget(self.art_info)
        rb = QPushButton("Replace Artwork…"); rb.clicked.connect(self.replace_found_art); lay.addWidget(rb)
        lay.addStretch(); return w

    def _serato_tab(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.serato_info = QLabel("Select an MP3"); self.serato_info.setWordWrap(True); lay.addWidget(self.serato_info)
        self.cue_tree = QTreeWidget(); self.cue_tree.setHeaderLabels(["Type", "#", "Time", "Name", "Colour"])
        lay.addWidget(self.cue_tree); return w

    # ---- loading
    def load_paths(self, paths):
        loaded, errors = [], []
        for p in tc.scan(paths):
            try: loaded.append(tc.load(p))
            except Exception as e: errors.append(f"{os.path.basename(p)}: {e}")
        self.model.add(loaded)
        self.statusBar().showMessage(f"Loaded {len(loaded)} file(s)" + (f", {len(errors)} error(s)" if errors else ""))
        if errors: QMessageBox.warning(self, "Some files failed", "\n".join(errors[:20]))
    def add_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Add files", "", "Audio (*.mp3 *.m4a *.mp4 *.wma *.asf)")
        self.load_paths(fs)
    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder")
        if d: self.load_paths([d])
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()
    def dropEvent(self, e): self.load_paths([u.toLocalFile() for u in e.mimeData().urls()])
    def clear(self):
        if any(t.dirty for t in self.model.tracks) and QMessageBox.question(
                self, "Unsaved changes", "Discard unsaved changes?") != QMessageBox.Yes: return
        self.model.beginResetModel(); self.model.tracks = []; self.model.endResetModel()

    # ---- selection / batch edit
    def rows(self): return sorted({i.row() for i in self.view.selectionModel().selectedRows()})
    def current(self):
        r = self.rows(); return self.model.tracks[r[0]] if r else None
    def on_select(self, *_):
        sel = [self.model.tracks[r] for r in self.rows()]
        for k, e in self.editors.items():
            vals = {t.tags.get(k, "") for t in sel}
            if e.isEditable():
                e.clear(); e.addItem(KEEP if len(vals) > 1 else (next(iter(vals)) if vals else ""))
                e.addItems(sorted(v for v in vals if v)); e.setCurrentIndex(0)
            else: e.setCurrentText(KEEP if len(vals) > 1 else (next(iter(vals)) if vals else ""))
        self._pix(self.cover, sel[0].cover if sel else None, "No cover")
        self.show_lookup(sel[0] if sel else None); self.show_serato(sel[0] if sel else None)
    def apply_batch(self):
        rows = self.rows()
        if not rows: return
        for k, e in self.editors.items():
            v = e.currentText()
            if v == KEEP: continue
            if k == "rating" and v == "0": v = ""
            for r in rows: self.model.tracks[r].tags[k] = v
        self.model.refresh_rows(rows)
        self.statusBar().showMessage(f"Applied to {len(rows)} track(s) — not saved yet")
    def _pix(self, label, data, empty):
        if data:
            pm = QPixmap(); pm.loadFromData(data)
            label.setPixmap(pm.scaled(label.width(), label.height(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else: label.clear(); label.setText(empty)
    def set_cover(self):
        rows = self.rows()
        if not rows: return
        f, _ = QFileDialog.getOpenFileName(self, "Cover image", "", "Images (*.jpg *.jpeg *.png)")
        if not f: return
        data = open(f, "rb").read(); mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        for r in rows: self.model.tracks[r].cover, self.model.tracks[r].cover_mime = data, mime
        self.model.refresh_rows(rows); self.on_select()
    def remove_cover(self):
        rows = self.rows()
        for r in rows: self.model.tracks[r].cover = None
        self.model.refresh_rows(rows); self.on_select()

    # ---- Serato
    def show_serato(self, t):
        self.cue_tree.clear()
        if not t or t.ext != ".mp3": self.serato_info.setText("Serato data is read from MP3 files only"); return
        d = serato.read(t.path)
        if not d.has_serato:
            self.serato_info.setText("No Serato data in this file"); return
        self.serato_info.setText(f"BPM: {d.bpm or '–'}   Key: {d.key or '–'}   BPM lock: {d.bpm_lock}\n"
                                 f"Remixer: {d.remixer or '–'}   Grouping: {d.grouping or '–'}   Label: {d.label or '–'}\n"
                                 f"Track colour: {d.track_color or '–'}   Source: {d.source or '–'}\n"
                                 f"Frames: {', '.join(d.frames)}" + (f"\nWarnings: {'; '.join(d.warnings)}" if d.warnings else ""))
        for c in d.cues:
            it = QTreeWidgetItem(["Cue", str(c.index + 1), c.time, c.name, c.color]); it.setBackground(4, QBrush(QColor(c.color)))
            self.cue_tree.addTopLevelItem(it)
        for l in d.loops:
            self.cue_tree.addTopLevelItem(QTreeWidgetItem(["Loop", str(l.index + 1), f"{serato.fmt_ms(l.start_ms)} → {serato.fmt_ms(l.end_ms)}",
                                                           l.name + (" 🔒" if l.locked else ""), l.color]))

    # ---- online lookup
    def _run(self, jobs, mode, on_done_msg):
        if not jobs: return
        for b in self.btn.values(): b.setEnabled(False)
        w = LookupWorker(self.service_factory, self.cfg, jobs, mode); self.workers.append(w)
        self._pending = len(jobs)
        w.result.connect(self._on_result if mode == "meta" else self._on_art)
        w.finished_all.connect(lambda: self._done(w, on_done_msg))
        self.statusBar().showMessage(f"Looking up {len(jobs)} track(s)…"); w.start()
    def _done(self, w, msg):
        for b in self.btn.values(): b.setEnabled(True)
        self.statusBar().showMessage(msg); w.wait(); self.workers.remove(w)
    def do_lookup(self):
        ts = [self.model.tracks[r] for r in self.rows()]
        jobs = [(t, build_query(t.tags, t.path, t.duration, t.ids)) for t in ts]
        self._run(jobs, "meta", f"Lookup finished for {len(jobs)} track(s) — review, then Apply Metadata")
    def _on_result(self, t, res):
        if isinstance(res, Exception):
            self.statusBar().showMessage(f"{os.path.basename(t.path)}: {res}"); return
        t.lookup = res; t.manual_choice = False
        self._set_choice(t, res.best); t.proposal_art = res.artwork
        self._refresh_track(t)
    def _set_choice(self, t, c):
        t.proposal = None if c is None else {"artist": c.artist, "title": c.title, "album": c.album, "year": c.year_text, "_cand": c}
    def do_artwork(self):
        ts = [t for t in (self.model.tracks[r] for r in self.rows()) if t.proposal]
        jobs = [(t, (t.proposal["_cand"], t.lookup.query)) for t in ts]
        if not jobs: QMessageBox.information(self, "Artwork", "Run Lookup Metadata first."); return
        self._run(jobs, "art", f"Artwork search finished for {len(jobs)} track(s)")
    def _on_art(self, t, art):
        if isinstance(art, Artwork): t.proposal_art = art
        self._refresh_track(t)
    def _refresh_track(self, t):
        if t in self.model.tracks: self.model.refresh_rows([self.model.tracks.index(t)])
        if t is self.current(): self.show_lookup(t)
    def show_lookup(self, t):
        res = t.lookup if t else None; p = t.proposal if t else None
        for k, e in self.prop.items(): e.setText(p.get(k, "") if p else "")
        if not res:
            self.conf_label.setText("Select tracks and click Lookup Metadata"); self.year_kind.setText("")
            self.notes.setPlainText(""); self._pix(self.found_art, None, "No artwork found"); self.art_info.setText(""); return
        if res.error and not res.best: self.conf_label.setText(f"<span style='color:#d32f2f'>{res.error}</span>")
        elif not p: self.conf_label.setText("No match found — edit tags manually")
        else:
            c = p["_cand"]; lvl = self.cfg.label(c.score)
            txt = {"high": "High confidence", "medium": "Medium confidence", "manual": "Manual verification required"}[lvl]
            extra = " · auto-selected" if res.auto_selected and not t.manual_choice else (" · chosen by you" if t.manual_choice else "")
            self.conf_label.setText(f"<b style='color:{CONF_COLORS[lvl]}'>{c.score:.0f}% — {txt}</b> ({c.source}){extra}"
                                    f"<br>{len(res.candidates)} candidate(s)")
            self.year_kind.setText(c.year_kind)
            self.notes.setPlainText("\n".join(["⚠ " + f for f in c.flags] + c.year_notes +
                                              [f"Score breakdown: {c.breakdown}"]))
        a = t.proposal_art
        self._pix(self.found_art, a.data if a else None, "No artwork found")
        self.art_info.setText(f"{a.size_label} · {a.source}" if a else "")
    def _proposal_edited(self, k, v):
        t = self.current()
        if t and t.proposal is not None: t.proposal[k] = v
    def view_alternatives(self):
        t = self.current()
        if not t or not t.lookup or not t.lookup.candidates:
            QMessageBox.information(self, "Alternatives", "Run Lookup Metadata on this track first."); return
        d = AlternativesDialog(self, t.lookup)
        if d.exec() and d.choice is not None:
            self._set_choice(t, d.choice); t.manual_choice = True; t.proposal_art = None
            self._refresh_track(t)
            self.statusBar().showMessage("Match changed — click Find Album Artwork to fetch its cover")
    def replace_found_art(self):
        t = self.current()
        if not t: return
        f, _ = QFileDialog.getOpenFileName(self, "Artwork", "", "Images (*.jpg *.jpeg *.png)")
        if not f: return
        from lookup.sources import image_info
        data = open(f, "rb").read(); mime, w, h = image_info(data)
        t.proposal_art = Artwork(data, mime or "image/jpeg", w, h, f"Manual: {os.path.basename(f)}")
        self.show_lookup(t)
    def apply_metadata(self):
        """Copy the (user-editable) proposal into the tags. Nothing touches the file until Save."""
        applied, skipped = [], []
        for r in self.rows():
            t = self.model.tracks[r]
            if not t.proposal: continue
            c = t.proposal["_cand"]
            if self.cfg.label(c.score) == "manual" and not t.manual_choice:
                skipped.append(os.path.basename(t.path)); continue
            for k in ("artist", "title", "album"):
                v = t.proposal.get(k, "").strip()
                if v: t.tags[k] = v
            y = t.proposal.get("year", "").strip()
            if y.isdigit() and len(y) == 4: t.tags["year"] = y   # "Unknown" never overwrites
            if t.proposal_art: t.cover, t.cover_mime = t.proposal_art.data, t.proposal_art.mime or "image/jpeg"
            applied.append(r)
        self.model.refresh_rows(applied); self.on_select()
        msg = f"Applied to {len(applied)} track(s) — click Save Changes to write"
        if skipped:
            QMessageBox.information(self, "Needs verification", "Low-confidence matches were not applied. Use "
                                    "View Alternative Matches to confirm a match first:\n" + "\n".join(skipped[:20]))
        self.statusBar().showMessage(msg)

    # ---- save / rename / revert
    def save(self):
        todo = [i for i, t in enumerate(self.model.tracks) if t.dirty]
        errors = []
        for i in todo:
            try: tc.save(self.model.tracks[i], make_backup=self.backup_cb.isChecked())
            except Exception as e: errors.append(f"{os.path.basename(self.model.tracks[i].path)}: {e}")
        self.model.refresh_rows(todo); self.on_select()
        self.statusBar().showMessage(f"Saved {len(todo) - len(errors)} file(s)" if todo else "Nothing to save")
        if errors: QMessageBox.critical(self, "Save errors", "\n".join(errors[:20]))
    def revert(self):
        rows = self.rows()
        for r in rows:
            t = self.model.tracks[r]; t.tags = dict(t.original); t.cover = t.original_cover
        self.model.refresh_rows(rows); self.on_select()
    def rename(self):
        rows = self.rows() or list(range(len(self.model.tracks)))
        if any(self.model.tracks[r].dirty for r in rows):
            QMessageBox.information(self, "Save first", "Save your tag changes before renaming."); return
        pat, ok = QInputDialog.getText(self, "Rename from tags",
            "Pattern (%Track Number%, %Title%, %Artist%, %Album%, %Year%, %Album Artist%…):",
            text="%Track Number% - %Artist% - %Title%")
        if not ok: return
        preview = "\n".join(f"{os.path.basename(self.model.tracks[r].path)} → {tc.format_name(self.model.tracks[r], pat)}" for r in rows[:15])
        if QMessageBox.question(self, "Confirm rename", preview) != QMessageBox.Yes: return
        for r in rows: tc.rename(self.model.tracks[r], pat)
        self.model.refresh_rows(rows)

def main():
    app = QApplication(sys.argv); app.setApplicationName("Tagger")
    w = MainWindow(); w.show()
    if len(sys.argv) > 1: w.load_paths(sys.argv[1:])
    sys.exit(app.exec())

if __name__ == "__main__": main()
