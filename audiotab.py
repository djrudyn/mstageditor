"""The Audio Recognition tab."""
import asyncio, os
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit, QCheckBox, QLabel,
                               QProgressBar, QTreeWidget, QTreeWidgetItem)
import identify

class Worker(QThread):
    step = Signal(str); done = Signal(object, object)
    def __init__(self, w, tracks, job):
        super().__init__(w); self.w, self.tracks, self.job = w, tracks, job
        self.paused = self.stop = False
    def run(self):
        async def main():
            async with self.w.service_factory(self.w.cfg) as svc:
                for t in self.tracks:
                    while self.paused and not self.stop: await asyncio.sleep(0.2)
                    if self.stop: break
                    try: r = await self.job(svc, t, self.step.emit)
                    except Exception as e: r = e
                    self.done.emit(t, r)
        try: asyncio.run(main())
        except Exception as e: self.step.emit(str(e))

class AudioTab(QWidget):
    def __init__(self, w):
        super().__init__(); self.w = w; self.worker = None
        lay = QVBoxLayout(self)
        def button(text, fn, box=lay):
            b = QPushButton(text); b.clicked.connect(fn); box.addWidget(b); return b
        self.key = QLineEdit(str(w_settings().value("acoustid/key", "") or ""))
        self.key.setPlaceholderText("AcoustID API key"); lay.addWidget(self.key)
        self.auto = QCheckBox("Send fingerprints to AcoustID when needed"); lay.addWidget(self.auto)
        button("Metadata Lookup", w.do_lookup)
        self.starters = [button("Identify by Audio", lambda: self.start("audio")),
                         button("Smart Identify (selected tracks)", lambda: self.start("smart"))]
        self.bar = QProgressBar(); lay.addWidget(self.bar)
        self.info = QLabel("Select tracks, then choose a method."); self.info.setWordWrap(True); lay.addWidget(self.info)
        row = QHBoxLayout(); lay.addLayout(row)
        button("Pause / Resume", self.pause, row); button("Cancel", self.cancel, row)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Match", "Score", "Year", "Status"])
        self.tree.setColumnWidth(0, 210); self.tree.setColumnWidth(1, 50); self.tree.setColumnWidth(2, 50)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection); lay.addWidget(self.tree, 1)
        button("Accept Selected (then Save)", self.accept)

    def start(self, mode):
        tracks = [self.w.model.tracks[r] for r in self.w.targets()]
        if not tracks or (self.worker and self.worker.isRunning()): return
        w_settings().setValue("acoustid/key", self.key.text().strip())
        self.tree.clear(); self.counts = {"High": 0, "Needs review": 0, "Not identified": 0, "Error": 0}
        self.bar.setRange(0, len(tracks)); self.bar.setValue(0)
        allow = mode == "audio" or self.auto.isChecked()
        self.worker = Worker(self.w, tracks, lambda svc, t, say, key=self.key.text().strip(): identify.identify(svc, t, key, mode, allow, say))
        self.worker.step.connect(self.info.setText); self.worker.done.connect(self.add)
        self.worker.finished.connect(self.finished); self.worker.start()

    def add(self, t, r):
        name = os.path.basename(t.path)
        if isinstance(r, Exception):
            status = "Error"; item = QTreeWidgetItem([name, "", "", str(r)]); item.setToolTip(3, str(r))
        else:
            status = r["status"]; res = r["result"]; c = res.best if res else None
            label = f"{c.artist} - {c.title}" if c else name
            item = QTreeWidgetItem([label, f"{r['score']:.0f}", str(c.year or "") if c else "", f"{status} ({r['method']})"])
            item.setToolTip(0, f"{name}\n{c.album}\nMusicBrainz ID: {c.id}" if c else name)
            if c: item.setData(0, Qt.UserRole, (t, res, c))
            alts = [(x, x.best) for x in r["others"]] + ([(res, x) for x in res.candidates if x is not c][:4] if c else [])
            for x, a in alts:
                child = QTreeWidgetItem(item, [f"{a.artist} - {a.title} [{a.album}]", f"{a.score:.0f}", str(a.year or ""), "Alternative"])
                child.setData(0, Qt.UserRole, (t, x, a))
        self.tree.addTopLevelItem(item); self.counts[status] += 1; self.bar.setValue(self.bar.value() + 1)

    def finished(self):
        counts = "   ".join(f"{k}: {v}" for k, v in self.counts.items())
        self.info.setText(f"Identification complete. Processed {self.bar.value()} of {self.bar.maximum()}.\n{counts}")

    def pause(self):
        if self.worker: self.worker.paused = not self.worker.paused; self.info.setText("Paused" if self.worker.paused else "Resuming...")

    def cancel(self):
        if self.worker: self.worker.stop = True

    def accept(self):
        """Feed the chosen matches into the existing Apply Metadata step."""
        rows = []
        for item in self.tree.selectedItems():
            data = item.data(0, Qt.UserRole)
            if not data or data[0] not in self.w.model.tracks: continue
            t, res, c = data
            t.lookup = res; t.manual_choice = True; self.w._set_choice(t, c)
            t.proposal_art = res.artwork if c is res.best else None
            rows.append(self.w.model.tracks.index(t))
        if not rows: return
        self.w.targets = lambda: rows
        try: self.w.apply_metadata()
        finally: del self.w.targets
        self.w.genre_tab.start(rows)          # then suggest genres for the accepted tracks

def w_settings():
    import app
    return app.settings()
