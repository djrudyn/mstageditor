"""PySide6 GUI for MS Tag Editor."""
import asyncio, os, re, sys
from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QAbstractTableModel, QModelIndex, QThread, Signal, QSettings, QSize
from PySide6.QtGui import QCursor, QColor, QIcon, QPixmap, QAction, QBrush, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QTableView, QFileDialog, QWidget,
    QFormLayout, QLineEdit, QComboBox, QPushButton, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout,
    QSplitter, QProgressBar, QMenu, QColorDialog, QMessageBox, QInputDialog, QAbstractItemView, QToolBar, QTabWidget, QCheckBox,
    QPlainTextEdit, QDialog, QTableWidget, QTableWidgetItem, QDialogButtonBox, QTreeWidget, QTreeWidgetItem,
    QHeaderView, QStyledItemDelegate, QRadioButton, QGroupBox, QListWidget, QListWidgetItem, QListView, QScrollArea, QFrame)
import tagcore as tc
import serato
import textcase
import theme
import serato_colors
import genre
from types import SimpleNamespace
from audiotab import AudioTab, Worker
import artsearch
from genretab import GenreTab
from camelot import from_camelot, key_colour, to_camelot
from version import VERSION
from lookup import LookupConfig, build_query
from lookup.models import Artwork

APP_NAME = "MS Tag Editor"
STATUS_COLORS = {"loaded": QColor("#1e5bd8"),    # blue  - loaded, nothing to save
                 "modified": QColor("#d32f2f"),  # red   - unsaved edits
                 "saved": QColor("#2e7d32")}     # green - saved successfully
CONF_COLORS = {"high": "#2e7d32", "medium": "#e09100", "manual": "#d32f2f"}
KEEP = "<keep>"
ASSETS = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets")
COLS = ["check", "file"] + tc.FIELDS + ["match", "trackcolor"]
SERATO_FIELDS = ["bpm", "key", "remixer", "grouping", "label"]

def settings(): return QSettings("mstageditor", "MSTagEditor")

def default_service_factory(cfg):
    from lookup.service import LookupService
    return LookupService(cfg)

_COLOURS = {}  # (path, modified time) -> Serato track colour, so files are read once

def track_colour(t):
    pending = t.cue_renames.get("color")
    if pending: return "#" + pending
    if t.ext != ".mp3": return ""
    try: stamp = (t.path, os.path.getmtime(t.path))
    except OSError: return ""
    if stamp not in _COLOURS: _COLOURS[stamp] = serato.read(t.path).track_color
    return _COLOURS[stamp]

def sort_key(text):
    m = re.match(r"\s*(\d+(?:\.\d+)?)(.*)", text)
    return (0, float(m[1]), m[2].lower()) if m else (1, 0.0, text.lower())

class TrackModel(QAbstractTableModel):
    checks_changed = Signal()
    def __init__(self):
        super().__init__(); self.tracks = []; self.checked = set()   # ids of checked Track objects
    def rowCount(self, p=QModelIndex()): return len(self.tracks)
    def columnCount(self, p=QModelIndex()): return len(COLS)
    def sort(self, column, order=Qt.AscendingOrder):
        if COLS[column] == "check": return              # that header checks / unchecks all
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList(); held = [self.tracks[i.row()] for i in old]
        text = {id(t): str(self.data(self.index(r, column), Qt.EditRole) or "") for r, t in enumerate(self.tracks)}
        filled = sorted((t for t in self.tracks if text[id(t)]), key=lambda t: sort_key(text[id(t)]),
                        reverse=order == Qt.DescendingOrder)
        self.tracks[:] = filled + [t for t in self.tracks if not text[id(t)]]   # blanks stay at the bottom
        row = {id(t): r for r, t in enumerate(self.tracks)}
        self.changePersistentIndexList(old, [self.index(row[id(t)], i.column()) for i, t in zip(old, held)])
        self.layoutChanged.emit()
    def headerData(self, s, o, role=Qt.DisplayRole):
        if o != Qt.Horizontal: return None
        c = COLS[s]
        if role == Qt.DisplayRole:
            return {"check": "☑", "file": "File", "match": "Match", "trackcolor": "Track Colour"}.get(c) or tc.LABELS[c]
        if role == Qt.ToolTipRole and c == "check": return "Click to check / uncheck all"
    def data(self, idx, role=Qt.DisplayRole):
        t = self.tracks[idx.row()]; c = COLS[idx.column()]
        if c == "key" and role == Qt.DecorationRole:
            colour = key_colour(t.tags.get("key", ""))
            return QColor(colour) if colour else None
        if c == "trackcolor":
            value = track_colour(t)
            if role in (Qt.DisplayRole, Qt.EditRole): return serato_colors.describe(value)[0]
            if role == Qt.DecorationRole: return QColor(serato_colors.describe(value)[1]) if value else None
        if c == "check":
            if role == Qt.CheckStateRole: return Qt.Checked if id(t) in self.checked else Qt.Unchecked
            return None
        if role in (Qt.DisplayRole, Qt.EditRole):
            if c == "file": return os.path.basename(t.path)
            if c == "match": return t.lookup.summary if t.lookup else ""
            v = t.tags.get(c, "")
            if c == "key": v = to_camelot(v)
            if c == "rating" and role == Qt.DisplayRole and v: return "★" * int(v)
            return v
        if role == Qt.ForegroundRole: return QBrush(STATUS_COLORS[t.status])
        if role == Qt.ToolTipRole and c == "file": return t.path
    def flags(self, idx):
        f = super().flags(idx); c = COLS[idx.column()]
        if c == "check": return f | Qt.ItemIsUserCheckable
        return f | Qt.ItemIsEditable if c not in ("file", "match", "trackcolor") else f
    def setData(self, idx, value, role=Qt.EditRole):
        t = self.tracks[idx.row()]; c = COLS[idx.column()]
        if c == "check" and role == Qt.CheckStateRole:
            on = (value == Qt.Checked or value == Qt.Checked.value or value == 2)
            (self.checked.add if on else self.checked.discard)(id(t))
            self.dataChanged.emit(idx, idx); self.checks_changed.emit(); return True
        if role != Qt.EditRole: return False
        value = str(value)
        if t.tags.get(c, "") == value: return True        # unchanged edit must not turn the row red
        self.set_field([idx.row()], c, value); return True
    def set_check_all(self, on):
        self.checked = {id(t) for t in self.tracks} if on else set()
        if self.tracks: self.dataChanged.emit(self.index(0, 0), self.index(len(self.tracks) - 1, 0))
        self.checks_changed.emit()
    def checked_rows(self): return [i for i, t in enumerate(self.tracks) if id(t) in self.checked]
    def set_field(self, rows, key, value):
        for r in rows: self.tracks[r].tags[key] = value
        self.refresh_rows(rows)
    def refresh_rows(self, rows):
        for r in rows: self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLS) - 1))
    def add(self, tracks):
        known = {t.path for t in self.tracks}
        tracks = [t for t in tracks if t.path not in known]
        if not tracks: return
        self.beginInsertRows(QModelIndex(), len(self.tracks), len(self.tracks) + len(tracks) - 1)
        self.tracks += tracks; self.endInsertRows()

class TrackView(QTableView):
    """A plain click inside a multi-row selection keeps the selection, so a cell can be double-clicked."""
    def selectionCommand(self, index, event=None):
        if (event is not None and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                                                   QEvent.MouseButtonDblClick)
                and event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier
                and self.selectionModel().isRowSelected(index.row(), QModelIndex())
                and len(self.selectionModel().selectedRows()) > 1):
            return QItemSelectionModel.NoUpdate
        return super().selectionCommand(index, event)

class BulkEditDelegate(QStyledItemDelegate):
    """Editing a cell in one of several highlighted rows offers to change that column in all of them."""
    def __init__(self, window):
        super().__init__(window); self.window = window; self._asking = False
    def setModelData(self, editor, model, index):
        if self._asking: return
        w = self.window; key = COLS[index.column()]; rows = w.rows(); ticked = w.model.checked_rows()
        if index.row() in ticked: rows = sorted(set(rows) | set(ticked))     # ticked tracks count too
        value = str(editor.property(editor.metaObject().userProperty().name()) or "").strip()
        if value == str(index.data(Qt.EditRole) or ""): return
        if value and ((key == "rating" and value not in ("0", "1", "2", "3", "4", "5"))
                      or (key == "bpm" and not value.replace(".", "", 1).isdigit())):
            w.statusBar().showMessage(f"Not a valid {tc.LABELS[key]}: {value}"); return
        if key == "rating" and value == "0": value = ""
        if len(rows) < 2 or index.row() not in rows:
            model.setData(index, from_camelot(value) if key == "key" else value); return
        self._asking = True
        try:
            yes = QMessageBox.question(w, "Change selected tracks",
                f"Change {tc.LABELS[key]} to “{value}” on {len(rows)} selected tracks?") == QMessageBox.Yes
        finally: self._asking = False
        if yes:
            model.set_field(rows, key, from_camelot(value) if key == "key" else value); w.on_select()
            w.statusBar().showMessage(f"Changed {len(rows)} track(s). Click Save to write")

async def suggest_genre(svc, track, res, discogs, lastfm):
    """Genre for the Lookup tab: blank unless both the match and the genre are reasonably sure."""
    if not res.best or res.best.score < genre.MEDIUM: return ""
    probe = SimpleNamespace(tags=track.tags, path=track.path, duration=track.duration, ids=track.ids, lookup=res)
    try: ranked = (await genre.lookup(svc, probe, discogs, lastfm, lambda s: None))["ranked"]
    except Exception: return ""                         # genre must never break the main lookup
    if not ranked or ranked[0][0] < genre.MEDIUM: return ""
    return ranked[0][2] or ranked[0][1]

class LookupWorker(QThread):
    """Runs async lookups on its own event loop so the UI never blocks."""
    result = Signal(object, object)      # Track, LookupResult | Artwork | Exception
    finished_all = Signal()
    def __init__(self, factory, cfg, jobs, mode):
        super().__init__(); self.factory, self.cfg, self.jobs, self.mode = factory, cfg, jobs, mode
    def run(self):
        async def main():
            async with self.factory(self.cfg) as svc:
                keys = [str(settings().value(k, "") or "") for k in ("discogs/token", "lastfm/key")]
                sem = asyncio.Semaphore(self.cfg.concurrency)
                async def one(track, payload):
                    async with sem:
                        try:
                            r = await (svc.lookup(payload) if self.mode == "meta" else svc.find_artwork(*payload))
                        except Exception as e: r = e
                        if self.mode == "meta" and not isinstance(r, Exception):
                            r.genre = await suggest_genre(svc, track, r, *keys)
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

class CaseFixDialog(QDialog):
    def __init__(self, parent, tracks):
        super().__init__(parent); self.setWindowTitle("Case Fix"); self.tracks = tracks
        lay = QVBoxLayout(self)
        box = QGroupBox("Style"); bl = QHBoxLayout(box)
        self.rb_title = QRadioButton("Title Case"); self.rb_caps = QRadioButton("ALL CAPS")
        self.rb_title.setChecked(True); bl.addWidget(self.rb_title); bl.addWidget(self.rb_caps); lay.addWidget(box)
        fb = QGroupBox("Fields"); fl = QGridLayout(fb); self.cbs = {}
        for i, f in enumerate(textcase.CASE_FIELDS):
            cb = QCheckBox(tc.LABELS[f]); cb.setChecked(f in textcase.DEFAULT_FIELDS); self.cbs[f] = cb
            fl.addWidget(cb, i // 3, i % 3); cb.toggled.connect(self.preview)
        lay.addWidget(fb)
        self.prev = QTableWidget(0, 2); self.prev.setHorizontalHeaderLabels(["Before", "After"])
        self.prev.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch); self.prev.setMinimumWidth(560)
        self.prev.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(QLabel(f"Preview ({len(tracks)} track(s); changes are saved only when you click Save):")); lay.addWidget(self.prev)
        self.rb_title.toggled.connect(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Ok).setText("Apply")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.preview()
    @property
    def mode(self): return "title" if self.rb_title.isChecked() else "caps"
    @property
    def fields(self): return [f for f, cb in self.cbs.items() if cb.isChecked()]
    def preview(self):
        fn = textcase.MODES[self.mode]; rows = []
        for t in self.tracks:
            for f in self.fields:
                v = t.tags.get(f, "")
                if v and fn(v) != v: rows.append((v, fn(v)))
                if len(rows) >= 40: break
        self.prev.setRowCount(len(rows))
        for i, (a, b) in enumerate(rows):
            self.prev.setItem(i, 0, QTableWidgetItem(a)); self.prev.setItem(i, 1, QTableWidgetItem(b))

# ---------------------------------------------------------------- rename builder
RENAME_TAGS = ["tracknumber", "artist", "title", "album", "albumartist", "year", "genre", "remixer", "label", "bpm", "key"]
SEPARATORS = [" - ", " ", "_", ".", "(", ")", "[", "]", ", "]
TAG_ROLE = Qt.UserRole          # ("tag", key) or ("text", literal)

def make_block(kind, value):
    text = tc.LABELS[value] if kind == "tag" else ("␣" if value == " " else value.replace(" ", "␣"))
    it = QListWidgetItem(text); it.setData(TAG_ROLE, [kind, value])
    it.setBackground(QBrush(QColor("#d6e4ff" if kind == "tag" else "#ececec")))
    it.setForeground(QBrush(QColor("#0b3d91" if kind == "tag" else "#333333")))
    it.setTextAlignment(Qt.AlignCenter)
    it.setToolTip("Drag into the pattern" if kind == "tag" else f"Text: '{value}'")
    return it

def _chip_list(widget):
    widget.setFlow(QListView.LeftToRight); widget.setWrapping(True); widget.setResizeMode(QListView.Adjust)
    widget.setSpacing(4); widget.setViewMode(QListView.ListMode)
    widget.setStyleSheet("QListWidget::item { border:1px solid #9bb3e0; border-radius:6px; padding:4px 8px; }")

class PaletteList(QListWidget):
    def __init__(self):
        super().__init__(); _chip_list(self)
        self.setDragDropMode(QAbstractItemView.DragOnly); self.setDefaultDropAction(Qt.CopyAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection); self.setMaximumHeight(96)

class PatternList(QListWidget):
    changed = Signal()
    def __init__(self):
        super().__init__(); _chip_list(self)
        self.setDragDropMode(QAbstractItemView.DragDrop); self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True); self.setMinimumHeight(56); self.setMaximumHeight(90)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setStyleSheet(self.styleSheet() + " QListWidget { border:2px dashed #7a9be0; background:#fafcff; }")
        m = self.model()
        for s in (m.rowsInserted, m.rowsRemoved, m.rowsMoved): s.connect(lambda *a: self.changed.emit())
        self.itemDoubleClicked.connect(lambda it: self.takeItem(self.row(it)))
    def dropEvent(self, e):
        if e.source() is not self: e.setDropAction(Qt.CopyAction)   # never remove blocks from the palette
        super().dropEvent(e)
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            for it in self.selectedItems(): self.takeItem(self.row(it))
        else: super().keyPressEvent(e)
    def tokens(self):
        return [tuple(self.item(i).data(TAG_ROLE)) for i in range(self.count())]
    def set_tokens(self, toks):
        self.clear()
        for k, v in toks: self.addItem(make_block(k, v))
        self.changed.emit()

def tokens_to_pattern(toks):
    return "".join(f"%{tc.LABELS[v]}%" if k == "tag" else v.replace("%", "") for k, v in toks)

def pattern_to_tokens(pat):
    import re
    by_label = {tc.LABELS[k].lower().replace(" ", ""): k for k in tc.FIELDS}
    toks = []
    for part in re.split(r"(%[^%]+%)", pat):
        if not part: continue
        if part.startswith("%") and part.endswith("%") and part[1:-1].lower().replace(" ", "") in by_label:
            toks.append(("tag", by_label[part[1:-1].lower().replace(" ", "")]))
        else: toks.append(("text", part))
    return toks

DEFAULT_PATTERN = "%Track Number% - %Artist% - %Title%"

class RenameDialog(QDialog):
    def __init__(self, parent, tracks):
        super().__init__(parent); self.setWindowTitle("Rename from Tags"); self.resize(820, 560); self.tracks = tracks
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>1.</b> Drag tag blocks and separators into the pattern box "
                             "(or double-click a block to add it). Drag inside the box to reorder; "
                             "double-click or press Delete to remove."))
        lay.addWidget(QLabel("Tags")); self.tags_palette = PaletteList()
        for k in RENAME_TAGS: self.tags_palette.addItem(make_block("tag", k))
        lay.addWidget(self.tags_palette)
        lay.addWidget(QLabel("Separators")); self.sep_palette = PaletteList(); self.sep_palette.setMaximumHeight(56)
        for s in SEPARATORS: self.sep_palette.addItem(make_block("text", s))
        lay.addWidget(self.sep_palette)
        for pal in (self.tags_palette, self.sep_palette):
            pal.itemDoubleClicked.connect(lambda it: self.pattern.addItem(make_block(*it.data(TAG_ROLE))))
        lay.addWidget(QLabel("<b>2.</b> File name pattern (the extension is kept automatically)"))
        self.pattern = PatternList(); lay.addWidget(self.pattern)
        row = QHBoxLayout()
        b_text = QPushButton("Add Text…"); b_text.clicked.connect(self.add_text)
        b_clear = QPushButton("Clear"); b_clear.clicked.connect(lambda: self.pattern.set_tokens([]))
        self.presets = QComboBox(); self.presets.setMinimumWidth(260)
        b_save = QPushButton("Save Preset"); b_save.clicked.connect(self.save_preset)
        b_del = QPushButton("Delete Preset"); b_del.clicked.connect(self.delete_preset)
        for w in (b_text, b_clear): row.addWidget(w)
        row.addStretch(); row.addWidget(QLabel("Presets:")); row.addWidget(self.presets); row.addWidget(b_save); row.addWidget(b_del)
        lay.addLayout(row)
        lay.addWidget(QLabel("<b>3.</b> Preview"))
        self.prev = QTableWidget(0, 2); self.prev.setHorizontalHeaderLabels(["Current name", "New name"])
        self.prev.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.prev.setEditTriggers(QAbstractItemView.NoEditTriggers); lay.addWidget(self.prev)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Ok).setText("Rename")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)
        self.pattern.changed.connect(self.preview)
        self._load_presets()
        self.presets.activated.connect(lambda i: self.pattern.set_tokens(pattern_to_tokens(self.presets.itemData(i))))
        self.pattern.set_tokens(pattern_to_tokens(settings().value("rename/last", DEFAULT_PATTERN)))
    def _load_presets(self):
        self.presets.clear()
        pats = settings().value("rename/presets", [DEFAULT_PATTERN, "%Artist% - %Title%", "%Artist% - %Title% (%Remixer%)"])
        if isinstance(pats, str): pats = [pats]
        for p in pats: self.presets.addItem(p.replace("%", ""), p)
    def _store_presets(self):
        settings().setValue("rename/presets", [self.presets.itemData(i) for i in range(self.presets.count())])
    def save_preset(self):
        p = self.pattern_text()
        if p and p not in [self.presets.itemData(i) for i in range(self.presets.count())]:
            self.presets.addItem(p.replace("%", ""), p); self._store_presets()
        self.presets.setCurrentIndex(self.presets.findData(p))
    def delete_preset(self):
        i = self.presets.currentIndex()
        if i >= 0: self.presets.removeItem(i); self._store_presets()
    def add_text(self):
        s, ok = QInputDialog.getText(self, "Add text", "Text to insert:")
        if ok and s: self.pattern.addItem(make_block("text", s.replace("/", "-")))
    def pattern_text(self): return tokens_to_pattern(self.pattern.tokens())
    def preview(self):
        pat = self.pattern_text(); n = min(len(self.tracks), 200)
        self.prev.setRowCount(n)
        for i, t in enumerate(self.tracks[:n]):
            self.prev.setItem(i, 0, QTableWidgetItem(os.path.basename(t.path)))
            self.prev.setItem(i, 1, QTableWidgetItem(tc.format_name(t, pat) if pat else ""))
    def accept(self):
        if not self.pattern.count(): QMessageBox.information(self, "Rename", "Add at least one block."); return
        settings().setValue("rename/last", self.pattern_text()); super().accept()

def _form():
    """Same layout on every platform (macOS otherwise centres the fields)."""
    f = QFormLayout(); f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setFormAlignment(Qt.AlignLeft | Qt.AlignTop); f.setLabelAlignment(Qt.AlignLeft)
    return f

def fit_tree_height(tree, max_rows=14):
    """Size a tree/table to its rows so there's no empty white space below them."""
    n = tree.topLevelItemCount()
    rh = max((tree.visualItemRect(tree.topLevelItem(i)).height() for i in range(min(n, 1))), default=0)          or tree.sizeHintForRow(0) or 22
    rh = max(rh, tree.fontMetrics().height() + 6)
    sb = tree.horizontalScrollBar().sizeHint().height()      # room for the horizontal scrollbar
    tree.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if n > max_rows else Qt.ScrollBarAlwaysOff)
    h = tree.header().sizeHint().height() + rh * max(1, min(n, max_rows)) + 2 * tree.frameWidth() + sb + 4
    tree.setFixedHeight(h)

class MainWindow(QMainWindow):
    def __init__(self, cfg=None, service_factory=default_service_factory):
        super().__init__(); self.setWindowTitle(APP_NAME); self.resize(1440, 800)
        try: self.cfg = cfg or LookupConfig.load()
        except Exception: self.cfg = LookupConfig()
        self.service_factory = service_factory; self.workers = []
        self.model = TrackModel()
        self.view = TrackView(); self.view.setModel(self.model)
        self.view.setItemDelegate(BulkEditDelegate(self))
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setAlternatingRowColors(True); self.view.verticalHeader().setDefaultSectionSize(30)
        hh = self.view.horizontalHeader()
        hh.setSectionsMovable(True)                       # drag column headers to re-arrange
        hh.setSectionResizeMode(QHeaderView.Interactive)  # drag header edges to resize
        hh.setStretchLastSection(False); hh.setHighlightSections(False)
        hh.sectionClicked.connect(self._header_clicked)
        self.view.setColumnWidth(0, 34); self.view.setColumnWidth(1, 240)
        st = settings().value("table/header")
        if st is not None: hh.restoreState(st)
        self.view.doubleClicked.connect(self._cell_double_clicked)
        hh.setSortIndicator(0, Qt.AscendingOrder); self.view.setSortingEnabled(True)
        self.view.selectionModel().selectionChanged.connect(self.on_select)
        self.model.checks_changed.connect(self._update_count)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._scroll(self._tags_tab()), "Tags")
        self.tabs.addTab(self._scroll(self._lookup_tab()), "Lookup")
        self.tabs.addTab(self._scroll(self._serato_tab()), "Cue Points")
        self.tabs.setDocumentMode(True); self.tabs.tabBar().setExpanding(True)
        self.audio_tab = AudioTab(self); self.tabs.addTab(self.audio_tab, "Audio ID")
        self.genre_tab = GenreTab(self); self.tabs.addTab(self.genre_tab, "Genre")
        side = QWidget(); sl = QVBoxLayout(side); sl.setContentsMargins(0, 0, 0, 0); sl.addWidget(self.tabs)
        split = QSplitter(); split.addWidget(self.view); split.addWidget(side)
        split.setStretchFactor(0, 3); split.setSizes([1000, 420])
        central = QWidget(); cl = QVBoxLayout(central); cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(0)
        footer = QLabel(f"Developed by Major Soundz - V {VERSION}"); footer.setObjectName("footer")
        footer.setAlignment(Qt.AlignCenter); cl.addWidget(split, 1)
        self.progress = QProgressBar(); self.progress.setFormat("%v of %m tracks"); self.progress.setAlignment(Qt.AlignCenter)
        self.progress.hide(); cl.addWidget(self.progress); cl.addWidget(footer); self.setCentralWidget(central)
        tb = QToolBar("Main"); tb.setMovable(False); self.addToolBar(tb)
        logo = QLabel(); logo.setObjectName("logo")
        pm = QPixmap(os.path.join(ASSETS, "logo.png")); ratio = self.devicePixelRatioF()
        if not pm.isNull():
            pm = pm.scaledToHeight(int(52 * ratio), Qt.SmoothTransformation); pm.setDevicePixelRatio(ratio); logo.setPixmap(pm)
        tb.addWidget(logo); tb.addSeparator()
        for name, fn, key in [("Add Files…", self.add_files, "Ctrl+O"), ("Add Folder…", self.add_folder, "Ctrl+Shift+O"),
                              ("Save", self.save, "Ctrl+S"), ("Rename from Tags…", self.rename, "Ctrl+R"),
                              ("Case Fix…", self.case_fix, "Ctrl+K"), ("Revert", self.revert, None),
                              ("Clear List", self.clear, None)]:
            a = QAction(name, self); a.triggered.connect(fn)
            if key: a.setShortcut(QKeySequence(key))
            tb.addAction(a)
            if fn == self.save:
                self.save_button = tb.widgetForAction(a)
        for sig in (self.model.dataChanged, self.model.rowsInserted, self.model.modelReset):
            sig.connect(self._update_save_button)
        self.count_label = QLabel(""); self.statusBar().addPermanentWidget(self.count_label)
        self.setAcceptDrops(True); self.statusBar().showMessage("Drop files or folders here")

    @staticmethod
    def _scroll(w):
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.NoFrame); sa.setWidget(w); return sa

    # ---- panels
    def _tags_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); form = _form(); self.editors = {}
        for k in tc.FIELDS:
            e = QComboBox()
            if k == "rating": e.addItems(["", KEEP, "0", "1", "2", "3", "4", "5"])
            else: e.setEditable(True)
            e.currentTextChanged.connect(self._tags_form_changed)
            if e.isEditable(): e.lineEdit().returnPressed.connect(self._panel_enter)
            self.editors[k] = e; form.addRow(tc.LABELS[k], e)
        lay.addLayout(form)
        self.tags_apply = QPushButton("Apply"); self.tags_apply.setObjectName("primary")
        self.tags_apply.clicked.connect(self.apply_batch); self.tags_apply.setVisible(False); lay.addWidget(self.tags_apply)
        self.cover = QLabel("No cover"); self.cover.setFixedSize(200, 200)
        self.cover.setAlignment(Qt.AlignCenter); self.cover.setObjectName("cover"); lay.addWidget(self.cover)
        row = QHBoxLayout()
        b1 = QPushButton("Set cover…"); b1.clicked.connect(self.set_cover)
        b2 = QPushButton("Remove cover"); b2.clicked.connect(self.remove_cover)
        row.addWidget(b1); row.addWidget(b2); lay.addLayout(row); lay.addStretch()
        self._tags_initial = {}
        return w

    def _lookup_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); g = QGridLayout()
        self.btn = {}
        for i, (name, fn) in enumerate([("Lookup Metadata", self.do_lookup), ("Find Album Artwork", self.do_artwork),
                                        ("View Alternative Matches", self.view_alternatives),
                                        ("Apply Metadata", self.apply_current), ("Save Changes", self.save_current)]):
            b = QPushButton(name); b.clicked.connect(fn); self.btn[name] = b; g.addWidget(b, i // 2, i % 2)
        lay.addLayout(g)
        b = QPushButton("Search Artwork by Artist + Title"); b.clicked.connect(self.search_artwork); lay.addWidget(b)
        self.conf_label = QLabel("Select tracks and click Lookup Metadata"); self.conf_label.setWordWrap(True)
        lay.addWidget(self.conf_label)
        form = _form(); self.prop = {}; self.use = {}
        for k, lbl in [("artist", "Artist"), ("title", "Title"), ("album", "Album"), ("year", "Original Year"), ("genre", "Genre")]:
            e = QLineEdit(); e.textEdited.connect(lambda v, k=k: self._proposal_edited(k, v))
            self.prop[k] = e; form.addRow(self._tick(k, lbl), e)
        self.year_kind = QLabel(""); self.year_kind.setWordWrap(True); form.addRow("Year type", self.year_kind)
        lay.addLayout(form)
        self.notes = QPlainTextEdit(); self.notes.setReadOnly(True); self.notes.setMaximumHeight(110); lay.addWidget(self.notes)
        arts = QHBoxLayout(); lay.addLayout(arts)
        def art_box(title, empty):
            col = QVBoxLayout(); col.addWidget(QLabel(title)); box = QLabel(empty); box.setFixedSize(160, 160)
            box.setAlignment(Qt.AlignCenter); box.setObjectName("cover"); col.addWidget(box); arts.addLayout(col)
            return box
        self.current_art = art_box("Current artwork", "No cover")
        self.found_art = art_box("New artwork", "No artwork found")
        arts.addStretch()
        lay.addWidget(self._tick("artwork", "Replace artwork with the new one"))
        self.art_info = QLabel(""); self.art_info.setWordWrap(True); lay.addWidget(self.art_info)
        rb = QPushButton("Replace Artwork…"); rb.clicked.connect(self.replace_found_art); lay.addWidget(rb)
        lay.addStretch(); return w

    def _tick(self, k, text):
        """A remembered check box: only ticked fields are written by Apply Metadata."""
        box = QCheckBox(text); box.setChecked(str(settings().value(f"apply/{k}", "1")) == "1")
        box.toggled.connect(lambda on, k=k: settings().setValue(f"apply/{k}", "1" if on else "0"))
        self.use[k] = box; return box

    def _serato_tab(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.serato_info = QLabel("Select an MP3"); self.serato_info.setWordWrap(True); lay.addWidget(self.serato_info)
        row = QHBoxLayout(); row.addWidget(QLabel("Track colour"))
        self.color_button = QPushButton(); self.color_button.clicked.connect(self._pick_color)
        row.addWidget(self.color_button, 1); lay.addLayout(row)
        form = _form(); self.serato_edit = {}
        for k in SERATO_FIELDS:
            e = QLineEdit(); e.textEdited.connect(self._serato_form_changed); self.serato_edit[k] = e
            form.addRow(tc.LABELS[k], e)
        lay.addLayout(form)
        self.serato_apply = QPushButton("Apply"); self.serato_apply.setObjectName("primary")
        self.serato_apply.clicked.connect(self.apply_serato); self.serato_apply.setVisible(False)
        lay.addWidget(self.serato_apply)
        lay.addWidget(QLabel("<b>Cue points & loops</b>"))
        self.cue_hint = QLabel(""); self.cue_hint.setWordWrap(True); lay.addWidget(self.cue_hint)
        self.cue_tree = QTreeWidget(); self.cue_tree.setHeaderLabels(["Type", "#", "Time", "Name", "Colour"])
        self.cue_tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                      | QAbstractItemView.SelectedClicked)
        self.cue_tree.itemChanged.connect(self._cue_name_edited); self._filling_cues = False
        self.cue_tree.setRootIsDecorated(False); self.cue_tree.setAlternatingRowColors(True)
        h = self.cue_tree.header(); h.setSectionsMovable(True); h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(True)
        for i, wd in enumerate([60, 34, 150, 160]): self.cue_tree.setColumnWidth(i, wd)
        st = settings().value("serato/header")
        if st is not None: h.restoreState(st)
        lay.addWidget(self.cue_tree); fit_tree_height(self.cue_tree)
        lay.addStretch(); self._serato_initial = {}
        return w

    def _update_save_button(self, *_):
        b = self.save_button; dirty = any(t.dirty for t in self.model.tracks)
        if b.property("dirty") != dirty:
            b.setProperty("dirty", dirty); b.style().unpolish(b); b.style().polish(b)

    # ---- checkboxes / targets
    def _header_clicked(self, logical):
        if COLS[logical] == "check":
            self.model.set_check_all(len(self.model.checked) < len(self.model.tracks))
    def _update_count(self):
        n = len(self.model.checked_rows())
        self.count_label.setText(f"{n} checked" if n else "")
    def rows(self): return sorted({i.row() for i in self.view.selectionModel().selectedRows()})
    def targets(self):
        """Checked tracks if any are checked, otherwise the highlighted rows."""
        return self.model.checked_rows() or self.rows()
    def current(self):
        r = self.rows(); return self.model.tracks[r[0]] if r else None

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
        self.model.beginResetModel(); self.model.tracks = []; self.model.checked = set(); self.model.endResetModel()
        self._update_count()

    # ---- selection / Tags tab
    def on_select(self, *_):
        sel = [self.model.tracks[r] for r in self.rows()]
        self._tags_initial = {}
        for k, e in self.editors.items():
            vals = {t.tags.get(k, "") for t in sel}
            v = KEEP if len(vals) > 1 else (next(iter(vals)) if vals else "")
            e.blockSignals(True)
            if e.isEditable():
                e.clear(); e.addItem(v); e.addItems(sorted(x for x in vals if x and x != v)); e.setCurrentIndex(0)
            else: e.setCurrentText(v)
            e.blockSignals(False); self._tags_initial[k] = e.currentText()
        self.tags_apply.setVisible(False)
        self._pix(self.cover, sel[0].cover if sel else None, "No cover")
        self.show_lookup(sel[0] if sel else None); self.show_serato(sel[0] if sel else None)
    def _tags_changes(self):
        return {k: from_camelot(e.currentText()) if k == "key" else e.currentText() for k, e in self.editors.items()
                if e.currentText() != self._tags_initial.get(k, "") and e.currentText() != KEEP}
    def _tags_form_changed(self, *_):
        n = len(self._tags_changes()); self.tags_apply.setVisible(bool(n) and bool(self.targets()))
        self.tags_apply.setText(f"Apply ({n} field{'s' if n != 1 else ''})")
    def _panel_enter(self):
        """Enter in the Tags panel: confirm before changing several tracks."""
        rows = self.targets(); changes = self._tags_changes()
        if not rows or not changes: return
        what = ", ".join(f"{tc.LABELS[k]} to “{from_camelot(v) if k == 'key' else v}”" for k, v in changes.items())
        if len(rows) > 1 and QMessageBox.question(self, "Change selected tracks",
                f"Change {what} on {len(rows)} selected tracks?") != QMessageBox.Yes: return
        self.apply_batch()

    def apply_batch(self):
        """Apply only the fields the user changed, to the highlighted (or checked) tracks."""
        rows = self.targets(); changes = self._tags_changes()
        if not rows or not changes: return
        for k, v in changes.items():
            if k == "rating" and v == "0": v = ""
            for r in rows: self.model.tracks[r].tags[k] = v
        self.model.refresh_rows(rows); self.on_select()
        self.statusBar().showMessage(f"Applied {len(changes)} field(s) to {len(rows)} track(s) — click Save to write")
    def _pix(self, label, data, empty):
        if data:
            pm = QPixmap(); pm.loadFromData(data)
            if not pm.isNull():
                label.setPixmap(pm.scaled(label.width(), label.height(), Qt.KeepAspectRatio, Qt.SmoothTransformation)); return
        label.clear(); label.setText(empty)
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

    # ---- Serato tab
    def show_serato(self, t):
        self._filling_cues = True
        try: self._show_serato(t)
        finally: self._filling_cues = False
    def _cell_double_clicked(self, index):
        if COLS[index.column()] == "trackcolor":
            self._pick_color(at=QCursor.pos())

    def _color_rows(self):
        rows = self.rows(); ticked = self.model.checked_rows()
        return sorted(set(rows) | set(ticked)) if set(rows) & set(ticked) else rows

    def _pick_color(self, *_, at=None):
        menu = QMenu(self)
        for name, stored, shown in serato_colors.PALETTE:
            swatch = QPixmap(14, 14); swatch.fill(QColor(shown))
            menu.addAction(QIcon(swatch), name).setData(stored)
        picked = menu.exec(at or self.color_button.mapToGlobal(self.color_button.rect().bottomLeft()))
        if not picked: return
        sel = self._color_rows()
        ok = [r for r in sel if self.model.tracks[r].ext == ".mp3" and serato.can_set_color(self.model.tracks[r].path)[0]]
        if len(sel) > 1 and QMessageBox.question(self, "Track colour",
                f"Set the colour on {len(ok)} of {len(sel)} selected tracks?") != QMessageBox.Yes: return
        for r in ok: self.model.tracks[r].cue_renames["color"] = picked.data()[1:]
        self.model.refresh_rows(ok); self.show_serato(self.current())
        self.statusBar().showMessage(f"Colour set on {len(ok)} track(s). Click Save to write")

    def _show_color(self, t):
        ok, why = serato.can_set_color(t.path) if t and t.ext == ".mp3" else (False, "MP3 files only")
        color = ""
        if ok:
            pending = t.cue_renames.get("color")
            color = "#" + pending if pending else serato.read(t.path).track_color
        name, shown = serato_colors.describe(color)
        self.color_button.setEnabled(ok); self.color_button.setText(name or ("Not set - click to choose" if ok else "Not available"))
        self.color_button.setToolTip("" if ok else why)
        ink = "white" if shown and QColor(shown).lightness() < 140 else "black"
        self.color_button.setStyleSheet(f"background:{shown}; color:{ink}" if shown else "")

    def _show_serato(self, t):
        self._show_color(t)
        self.cue_tree.clear(); self._serato_initial = {}; self._cue_track = t; self.cue_hint.setText("")
        sel = [self.model.tracks[r] for r in self.rows()]
        for k, e in self.serato_edit.items():
            vals = {to_camelot(x.tags.get(k, "")) if k == "key" else x.tags.get(k, "") for x in sel}
            v = "" if not vals else (next(iter(vals)) if len(vals) == 1 else "")
            e.setText(v); e.setPlaceholderText("(multiple values)" if len(vals) > 1 else "")
            e.setEnabled(bool(sel)); self._serato_initial[k] = v
        self.serato_apply.setVisible(False)
        if not t or t.ext != ".mp3":
            self.serato_info.setText("Cue points are read from MP3 files only" if t else "Select a track")
            fit_tree_height(self.cue_tree); return
        d = serato.read(t.path)
        if not d.has_serato:
            self.serato_info.setText("No Serato data (cue points) in this file")
        else:
            self.serato_info.setText(f"BPM lock: {'on' if d.bpm_lock else 'off'}\n"
                                     f"Source: {d.source or '–'} · {len(d.cues)} cue(s), {len(d.loops)} loop(s)"
                                     + (f"\nWarnings: {'; '.join(d.warnings)}" if d.warnings else ""))
        ok, why = serato.can_rename(t.path) if d.cues else (False, "")
        if d.cues:
            self.cue_hint.setText("<small>Double-click a cue name to rename it. Click Save to write "
                                  "(a backup of the original is kept in .tagger-backup).</small>" if ok
                                  else f"<small style='color:#b00'>Renaming unavailable: {why}</small>")
        for c in d.cues:
            pending = t.cue_renames.get(c.index)
            it = QTreeWidgetItem(["Cue", str(c.index + 1), c.time, pending if pending is not None else c.name, c.color])
            it.setData(0, Qt.UserRole, c.index); it.setData(3, Qt.UserRole, c.name)
            it.setBackground(4, QBrush(QColor(c.color)))
            if ok: it.setFlags(it.flags() | Qt.ItemIsEditable)
            if pending is not None:
                f = it.font(3); f.setItalic(True); it.setFont(3, f); it.setForeground(3, QBrush(STATUS_COLORS["modified"]))
            self.cue_tree.addTopLevelItem(it)
        for l in d.loops:
            self.cue_tree.addTopLevelItem(QTreeWidgetItem(["Loop", str(l.index + 1),
                f"{serato.fmt_ms(l.start_ms)} → {serato.fmt_ms(l.end_ms)}", l.name + (" 🔒" if l.locked else ""), l.color]))
        fit_tree_height(self.cue_tree)
    def _cue_name_edited(self, it, col):
        """Only the Name column of Cue rows is editable; everything else reverts."""
        if self._filling_cues or col != 3 or it.data(0, Qt.UserRole) is None: return
        t = self._cue_track
        if t is None: return
        idx, original = it.data(0, Qt.UserRole), it.data(3, Qt.UserRole)
        new = serato.clean_cue_name(it.text(3))
        if new == t.cue_renames.get(idx, original): self.show_serato(t); return
        sel = [self.model.tracks[r] for r in self.rows()]
        targets = {}                                  # track row -> that track's name for this cue slot
        for r in self.rows():
            x = self.model.tracks[r]
            if x.ext != ".mp3" or not serato.can_rename(x.path)[0]: continue
            for cue in serato.read(x.path).cues:
                if cue.index == idx: targets[r] = cue.name
        if len(sel) > 1 and QMessageBox.question(self, "Rename cue on selected tracks",
                f"Rename cue {idx + 1} to “{new}” on {len(targets)} of {len(sel)} selected tracks?"
                + ("\n\nTracks without this cue, or locked for renaming, are skipped."
                   if len(targets) < len(sel) else "")) != QMessageBox.Yes:
            self.show_serato(t); return
        for r, name in targets.items():
            x = self.model.tracks[r]
            if new == name: x.cue_renames.pop(idx, None)
            else: x.cue_renames[idx] = new
        self.model.refresh_rows(list(targets)); self.show_serato(t)
        self.statusBar().showMessage(f"Cue {idx + 1} renamed on {len(targets)} track(s). Click Save to write")

    def _serato_changes(self):
        return {k: e.text().strip() for k, e in self.serato_edit.items()
                if e.text().strip() != self._serato_initial.get(k, "")}
    def _serato_form_changed(self, *_):
        self.serato_apply.setVisible(bool(self._serato_changes()))
    def apply_serato(self):
        rows = self.rows(); ch = self._serato_changes()
        if not rows or not ch: return
        if "bpm" in ch and ch["bpm"]:
            try: float(ch["bpm"])
            except ValueError: QMessageBox.warning(self, "BPM", "BPM must be a number"); return
        for r in rows:
            for k, v in ch.items(): self.model.tracks[r].tags[k] = v
        self.model.refresh_rows(rows); self.on_select()
        self.statusBar().showMessage(f"Applied {len(ch)} field(s) to {len(rows)} track(s) — click Save to write")

    # ---- online lookup
    def _run(self, jobs, mode, on_done_msg):
        if not jobs: return
        for b in self.btn.values(): b.setEnabled(False)
        w = LookupWorker(self.service_factory, self.cfg, jobs, mode); self.workers.append(w)
        self._pending = len(jobs)
        w.result.connect(self._on_result if mode == "meta" else self._on_art)
        w.finished_all.connect(lambda: self._done(w, on_done_msg))
        self.progress.setRange(0, len(jobs) if len(jobs) > 1 else 0)     # one track: a moving "busy" bar
        self.progress.setValue(0); self.progress.show()
        w.result.connect(lambda *_: self.progress.setValue(self.progress.value() + 1))
        self.statusBar().showMessage(f"Looking up {len(jobs)} track(s)…"); w.start()
    def _done(self, w, msg):
        for b in self.btn.values(): b.setEnabled(True)
        self.statusBar().showMessage(msg); w.wait(); self.workers.remove(w)
        if not self.workers: self.progress.hide()
    def do_lookup(self):
        ts = [self.model.tracks[r] for r in self.targets()]
        jobs = [(t, build_query(t.tags, t.path, t.duration, t.ids)) for t in ts]
        self._run(jobs, "meta", f"Lookup finished for {len(jobs)} track(s) — review, then Apply Metadata")
    def _on_result(self, t, res):
        if isinstance(res, Exception):
            self.statusBar().showMessage(f"{os.path.basename(t.path)}: {res}"); return
        t.lookup = res; t.manual_choice = False
        self._set_choice(t, res.best); t.proposal_art = res.artwork
        self._refresh_track(t)
    def _set_choice(self, t, c):
        t.proposal = None if c is None else {"artist": c.artist, "title": c.title, "album": c.album, "year": c.year_text,
                                            "genre": getattr(t.lookup, "genre", ""), "_cand": c}
    def do_artwork(self):
        ts = [t for t in (self.model.tracks[r] for r in self.targets()) if t.proposal]
        jobs = [(t, (t.proposal["_cand"], t.lookup.query)) for t in ts]
        if not jobs: QMessageBox.information(self, "Artwork", "Run Lookup Metadata first."); return
        self._run(jobs, "art", f"Artwork search finished for {len(jobs)} track(s)")
    def search_artwork(self):
        """Artwork for the highlighted track from its current tags; no lookup needed."""
        t = self.current()
        if not t or (getattr(self, "art_worker", None) and self.art_worker.isRunning()): return
        self._commit_pending_edits()
        self.progress.setRange(0, 0); self.progress.show()
        self.art_worker = Worker(self, [t], artsearch.search)
        self.art_worker.step.connect(self.statusBar().showMessage); self.art_worker.done.connect(self._art_found)
        self.art_worker.finished.connect(self.progress.hide); self.art_worker.start()

    def _art_found(self, t, results):
        if t not in self.model.tracks: return
        if isinstance(results, Exception): QMessageBox.warning(self, "Artwork", str(results)); return
        if not results: QMessageBox.information(self, "Artwork", "No artwork found for this artist and title."); return
        art = artsearch.choose(self, results)
        if not art: return
        t.proposal_art = art
        if t is self.current(): self.show_lookup(t)
        self.statusBar().showMessage("Tick 'Replace artwork', click Apply Metadata, then Save Changes")

    def _on_art(self, t, art):
        if isinstance(art, Artwork): t.proposal_art = art
        self._refresh_track(t)
    def _refresh_track(self, t):
        if t in self.model.tracks: self.model.refresh_rows([self.model.tracks.index(t)])
        if t is self.current(): self.show_lookup(t)
    def show_lookup(self, t):
        res = t.lookup if t else None; p = t.proposal if t else None
        self._pix(self.current_art, t.cover if t else None, "No cover")
        for k, e in self.prop.items(): e.setText(p.get(k, "") if p else "")
        if not res:
            self.conf_label.setText("Select tracks and click Lookup Metadata"); self.year_kind.setText("")
            self.notes.setPlainText("")
            a = t.proposal_art if t else None                      # artwork can be found without a lookup
            self._pix(self.found_art, a.data if a else None, "No artwork found")
            self.art_info.setText(f"{a.size_label} · {a.source}" if a else ""); return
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
    def apply_current(self):
        """Lookup tab: apply the ticked fields, as shown, to the one highlighted track.
        No score threshold here: you are looking at this track and chose to apply it."""
        t = self.current()
        if not t: return
        values = {k: e.text().strip() for k, e in self.prop.items() if self.use[k].isChecked()}
        for k, v in values.items():
            if v and (k != "year" or (v.isdigit() and len(v) == 4)): t.tags[k] = v
        art = t.proposal_art if self.use["artwork"].isChecked() else None
        if art: t.cover, t.cover_mime = art.data, art.mime or "image/jpeg"
        self.model.refresh_rows([self.model.tracks.index(t)]); self.on_select()
        self.statusBar().showMessage(f"Applied to {os.path.basename(t.path)} — click Save Changes to write")

    def apply_metadata(self):
        """Copy the (user-editable) proposal into the tags. Nothing touches the file until Save."""
        applied, skipped = [], []
        for r in self.targets():
            t = self.model.tracks[r]
            if not t.proposal: continue
            c = t.proposal["_cand"]
            if self.cfg.label(c.score) == "manual" and not t.manual_choice:
                skipped.append(os.path.basename(t.path)); continue
            for k in ("artist", "title", "album", "genre"):
                if not self.use[k].isChecked(): continue
                v = t.proposal.get(k, "").strip()
                if v: t.tags[k] = v
            y = t.proposal.get("year", "").strip()
            if self.use["year"].isChecked() and y.isdigit() and len(y) == 4: t.tags["year"] = y   # "Unknown" never overwrites
            if t.proposal_art and self.use["artwork"].isChecked(): t.cover, t.cover_mime = t.proposal_art.data, t.proposal_art.mime or "image/jpeg"
            applied.append(r)
        self.model.refresh_rows(applied); self.on_select()
        msg = f"Applied to {len(applied)} track(s) — click Save Changes to write"
        if skipped:
            QMessageBox.information(self, "Needs verification", "Low-confidence matches were not applied. Use "
                                    "View Alternative Matches to confirm a match first:\n" + "\n".join(skipped[:20]))
        self.statusBar().showMessage(msg)

    # ---- case fix / save / rename / revert
    def case_fix(self):
        rows = self.targets()
        if not rows: QMessageBox.information(self, "Case Fix", "Select or check some tracks first."); return
        d = CaseFixDialog(self, [self.model.tracks[r] for r in rows])
        if d.exec():
            n = textcase.fix_tracks([self.model.tracks[r] for r in rows], d.mode, d.fields)
            self.model.refresh_rows(rows); self.on_select()
            self.statusBar().showMessage(f"Case fixed on {n} track(s) — click Save to write")
    def _commit_pending_edits(self):
        """Close any open cell editor so its value is committed BEFORE saving (otherwise the edit lands
        after the save and the row turns red again)."""
        fw = QApplication.focusWidget()
        if fw is not None and self.view.isAncestorOf(fw) and fw is not self.view:
            self.view.setFocus(); QApplication.processEvents()
        if not self.tags_apply.isHidden() or not self.serato_apply.isHidden():
            if QMessageBox.question(self, "Unapplied changes",
                                    "You have edited fields in the side panel but not clicked Apply.\nApply them before saving?") == QMessageBox.Yes:
                if not self.tags_apply.isHidden(): self.apply_batch()
                if not self.serato_apply.isHidden(): self.apply_serato()
    def save_current(self):
        t = self.current()
        if t: self._save(only=t)
    def save(self):
        self._save()
    def _save(self, only=None):
        self._commit_pending_edits()
        todo = [i for i, t in enumerate(self.model.tracks) if t.dirty and (only is None or t is only)]
        errors = []
        for i in todo:
            try: tc.save(self.model.tracks[i])
            except Exception as e: errors.append(f"{os.path.basename(self.model.tracks[i].path)}: {e}")
        self.model.refresh_rows(todo); self.on_select()
        still = [os.path.basename(self.model.tracks[i].path) for i in todo if self.model.tracks[i].dirty]
        self.statusBar().showMessage(f"Saved {len(todo) - len(errors)} file(s)" if todo else "Nothing to save")
        if errors: QMessageBox.critical(self, "Save errors", "\n".join(errors[:20]))
        elif still: QMessageBox.warning(self, "Not fully saved", "These files still differ after saving:\n" + "\n".join(still[:20]))
    def revert(self):
        rows = self.targets()
        for r in rows:
            t = self.model.tracks[r]; t.tags = dict(t.original); t.cover = t.original_cover; t.cue_renames = {}
        self.model.refresh_rows(rows); self.on_select()
    def rename(self):
        rows = self.targets() or list(range(len(self.model.tracks)))
        if not rows: return
        if any(self.model.tracks[r].dirty for r in rows):
            QMessageBox.information(self, "Save first", "Save your tag changes before renaming."); return
        d = RenameDialog(self, [self.model.tracks[r] for r in rows])
        if not d.exec(): return
        pat = d.pattern_text(); errors = []
        for r in rows:
            try: tc.rename(self.model.tracks[r], pat)
            except OSError as e: errors.append(f"{os.path.basename(self.model.tracks[r].path)}: {e}")
        self.model.refresh_rows(rows)
        self.statusBar().showMessage(f"Renamed {len(rows) - len(errors)} file(s)")
        if errors: QMessageBox.warning(self, "Rename errors", "\n".join(errors[:20]))
    def closeEvent(self, e):
        s = settings()
        s.setValue("table/header", self.view.horizontalHeader().saveState())
        s.setValue("serato/header", self.cue_tree.header().saveState())
        if any(t.dirty for t in self.model.tracks) and QMessageBox.question(
                self, "Unsaved changes", "Quit without saving your changes?") != QMessageBox.Yes:
            e.ignore(); return
        super().closeEvent(e)

def main():
    app = QApplication(sys.argv); theme.apply(app); app.setApplicationName(APP_NAME); app.setOrganizationName("mstageditor")
    app.setWindowIcon(QIcon(os.path.join(ASSETS, "icon.png")))
    w = MainWindow(); w.show()
    args = [a for a in sys.argv[1:] if not a.startswith("-psn")]   # Finder adds -psn_ args on old macOS
    if args: w.load_paths(args)
    sys.exit(app.exec())

if __name__ == "__main__": main()
