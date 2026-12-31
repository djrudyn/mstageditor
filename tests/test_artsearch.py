import asyncio, types
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
import artsearch

def test_search_uses_artist_and_title_and_survives_one_source_failing():
    img = QImage(600, 600, QImage.Format_RGB32); img.fill(0); buf = QBuffer(); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG")
    png = bytes(buf.data()); asked = []
    class Http:
        async def get_json(self, url, params):
            asked.append(params)
            if "deezer" in url: raise RuntimeError("down")
            return {"results": [{"artworkUrl100": "https://x/100x100bb.jpg", "collectionName": "Views"}]}
        async def get_bytes(self, url): return png
    t = types.SimpleNamespace(tags={"artist": "Drake", "title": "One Dance"}, path="/x/a.mp3", duration=200, ids={})
    (art, album), = asyncio.run(artsearch.search(types.SimpleNamespace(http=Http()), t, lambda s: None))
    assert (album, art.width, art.source) == ("Views", 600, "iTunes") and "Drake" in asked[0]["term"]
