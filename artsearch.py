"""Album artwork from just the artist and title (iTunes and Deezer)."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout
from lookup.models import Artwork
from lookup.normalize import build_query

async def search(svc, t, say):
    q = build_query(t.tags, t.path, t.duration, t.ids)
    artist, title = q.artist, q.base_title or q.title
    if not artist or not title: raise ValueError("This track needs an artist and a title")
    say("Searching for artwork...")
    found, errors = [], []                                  # (url, album, source)

    async def itunes():
        d = await svc.http.get_json("https://itunes.apple.com/search",
                                    {"term": f"{artist} {title}", "entity": "song", "limit": 12}) or {}
        found.extend((x["artworkUrl100"].replace("100x100", "600x600"), x.get("collectionName", ""), "iTunes")
                     for x in d.get("results", []) if x.get("artworkUrl100"))
    async def deezer():
        d = await svc.http.get_json("https://api.deezer.com/search",
                                    {"q": f'artist:"{artist}" track:"{title}"', "limit": 12}) or {}
        found.extend((a["cover_xl"], a.get("title", ""), "Deezer")
                     for a in (x.get("album", {}) for x in d.get("data", [])) if a.get("cover_xl"))
    for provider in (itunes, deezer):
        try: await provider()
        except Exception as e: errors.append(str(e))        # the other source may still work

    out, seen = [], set()
    for url, album, source in found:
        if url in seen or len(out) == 8: continue
        seen.add(url)
        try: data = await svc.http.get_bytes(url)
        except Exception: continue
        img = QImage.fromData(data or b"")
        if img.isNull(): continue
        mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        out.append((Artwork(data, mime, img.width(), img.height(), source, url), album))
    if not out and errors: raise RuntimeError(errors[0])
    return out

def choose(parent, results):
    """Show the covers found; returns the chosen Artwork or None."""
    d = QDialog(parent); d.setWindowTitle("Choose artwork"); d.resize(720, 460)
    lay = QVBoxLayout(d); covers = QListWidget(); lay.addWidget(covers)
    covers.setViewMode(QListWidget.IconMode); covers.setIconSize(QSize(150, 150)); covers.setSpacing(8)
    covers.setResizeMode(QListWidget.Adjust); covers.setWordWrap(True); covers.setGridSize(QSize(170, 200))
    for art, album in results:
        pm = QPixmap(); pm.loadFromData(art.data)
        item = QListWidgetItem(QIcon(pm), f"{album[:40]}\n{art.source} {art.size_label}")
        item.setData(Qt.UserRole, art); covers.addItem(item)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); lay.addWidget(buttons)
    buttons.accepted.connect(d.accept); buttons.rejected.connect(d.reject)
    covers.itemDoubleClicked.connect(lambda *_: d.accept())
    return covers.currentItem().data(Qt.UserRole) if d.exec() and covers.currentItem() else None
