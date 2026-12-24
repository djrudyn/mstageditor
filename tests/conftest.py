import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Keep tests away from the real saved column layout and presets."""
    import app
    from PySide6.QtCore import QSettings
    path = str(tmp_path / "settings.ini")
    monkeypatch.setattr(app, "settings", lambda: QSettings(path, QSettings.IniFormat))
