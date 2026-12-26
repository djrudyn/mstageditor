"""The Genre tab."""
import os
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit, QLabel, QProgressBar,
                               QTreeWidget, QTreeWidgetItem, QComboBox)
import genre
from audiotab import Worker, w_settings

class GenreTab(QWidget):
    def __init__(self, w):
        super().__init__(); self.w = w; self.worker = None
        lay = QVBoxLayout(self)
        def button(text, fn, box=lay):
            b = QPushButton(text); b.clicked.connect(fn); box.addWidget(b); return b
        def secret(name, hint):
            e = QLineEdit(str(w_settings().value(name, "") or "")); e.setPlaceholderText(hint)
            e.setEchoMode(QLineEdit.Password); lay.addWidget(e); return e
        self.discogs = secret("discogs/token", "Discogs personal access token")
        self.lastfm = secret("lastfm/key", "Last.fm API key (optional)")
        button("Lookup Genre (selected tracks)", lambda: self.start())
        self.bar = QProgressBar(); lay.addWidget(self.bar)
        self.info = QLabel("Select one or more tracks."); self.info.setWordWrap(True); lay.addWidget(self.info)
        row = QHBoxLayout(); lay.addLayout(row)
        button("Pause / Resume", self.pause, row); button("Cancel", self.cancel, row)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Track / genre", "Score"])
        self.tree.setColumnWidth(0, 290); self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        lay.addWidget(self.tree, 1)
        self.format = QComboBox(); self.format.addItems(["Subgenre", "Genre", "Genre / Subgenre"]); lay.addWidget(self.format)
        button("Accept Selected (then Save)", self.accept)
        button("Edit Genre Mapping", self.edit_mapping)

    def start(self, rows=None):
        tracks = [self.w.model.tracks[r] for r in (rows or self.w.targets())]
        if not tracks or (self.worker and self.worker.isRunning()): return
        token, lastfm = self.discogs.text().strip(), self.lastfm.text().strip()
        w_settings().setValue("discogs/token", token); w_settings().setValue("lastfm/key", lastfm)
        self.tree.clear(); self.counts = {"High": 0, "Needs review": 0, "Unknown": 0}
        self.bar.setRange(0, len(tracks)); self.bar.setValue(0)
        self.worker = Worker(self.w, tracks, lambda svc, t, say: genre.lookup(svc, t, token, lastfm, say))
        self.worker.step.connect(self.info.setText); self.worker.done.connect(self.add)
        self.worker.finished.connect(lambda: self.info.setText("Finished.  " + "   ".join(f"{k}: {v}" for k, v in self.counts.items())))
        self.worker.start()

    def add(self, t, r):
        ranked = [] if isinstance(r, Exception) else r["ranked"]
        score = ranked[0][0] if ranked else 0
        status = "Unknown" if not ranked else "High" if score >= genre.HIGH else "Needs review"
        self.counts[status] += 1
        note = str(r) if isinstance(r, Exception) else "\n".join(
            [f"{p}: {', '.join(n)}" for p, n in r["sources"].items()] + r["errors"])
        if not ranked and not isinstance(r, Exception) and r["remix"]: status = "Genre requires verification"
        item = QTreeWidgetItem([f"{os.path.basename(t.path)} - {status}", str(score or "")])
        item.setToolTip(0, note)
        for i, (s, g, sub) in enumerate(ranked):
            child = QTreeWidgetItem(item, [f"{g} / {sub}" if sub else g, str(s)])
            child.setData(0, Qt.UserRole, (t, g, sub))
            if i == 0: item.setData(0, Qt.UserRole, (t, g, sub))
        for line in note.splitlines(): QTreeWidgetItem(item, [line, ""])
        self.tree.addTopLevelItem(item); item.setExpanded(self.bar.maximum() == 1)
        self.bar.setValue(self.bar.value() + 1)

    def accept(self):
        done = 0
        for item in self.tree.selectedItems():
            data = item.data(0, Qt.UserRole)
            if not data or data[0] not in self.w.model.tracks: continue
            t, g, sub = data; f = self.format.currentText()
            value = g if f == "Genre" or not sub else sub if f == "Subgenre" else f"{g} / {sub}"
            self.w.model.set_field([self.w.model.tracks.index(t)], "genre", value); done += 1
        if done: self.w.on_select(); self.info.setText(f"Genre set on {done} track(s). Click Save to write.")

    def pause(self):
        if self.worker: self.worker.paused = not self.worker.paused

    def cancel(self):
        if self.worker: self.worker.stop = True

    def edit_mapping(self):
        folder = os.path.dirname(self.w.cfg.cache_dir); genre.mapping(folder)
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(folder, "genres.json")))
