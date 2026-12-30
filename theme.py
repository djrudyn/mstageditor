"""Light theme for MS Tag Editor. Change the colours here."""
from PySide6.QtGui import QColor, QPalette

BG, PANEL, FIELD, LINE = "#f5f6f8", "#ffffff", "#ffffff", "#d5d8e0"
TEXT, MUTED, ACCENT = "#1f2330", "#5f6577", "#2633ea"

QSS = f"""
QToolBar {{ background:{PANEL}; border:0; border-bottom:2px solid {ACCENT}; padding:8px 12px; spacing:8px; }}
QToolBar::separator {{ background:{LINE}; width:1px; margin:6px 8px; }}
QLabel#logo {{ background:transparent; }}
QToolButton {{ background:{PANEL}; border:1px solid {LINE}; border-radius:6px; padding:8px 14px; font-weight:600; }}
QToolButton:hover {{ border-color:{ACCENT}; color:{ACCENT}; }}
QToolButton:pressed {{ background:#e6e9fd; }}
QTreeWidget::item {{ min-height:30px; }}
QAbstractItemView QLineEdit {{ padding:0 4px; border-radius:0; }}
QLabel#footer {{ background:{PANEL}; color:{ACCENT}; font-weight:bold; border-top:1px solid {LINE}; padding:6px; }}
QToolButton[dirty="true"] {{ background:#c62828; color:white; font-weight:bold; }}
QPushButton {{ background:{PANEL}; border:1px solid {LINE}; border-radius:6px; padding:6px 14px; }}
QPushButton:hover {{ border-color:{ACCENT}; }}
QPushButton:pressed {{ background:{LINE}; }}
QPushButton:focus {{ border-color:{ACCENT}; }}
QPushButton:disabled {{ color:{MUTED}; }}
QPushButton#primary, QPushButton:default {{ background:{ACCENT}; color:white; border-color:{ACCENT}; font-weight:bold; }}
QLineEdit, QPlainTextEdit {{ background:{FIELD}; border:1px solid {LINE}; border-radius:6px; padding:4px 6px; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border-color:{ACCENT}; }}
QTableView, QTreeWidget, QListWidget {{ background:{FIELD}; border:1px solid {LINE}; gridline-color:{PANEL}; }}
QTableView::indicator {{ width:13px; height:13px; border:1px solid {MUTED}; border-radius:3px; }}
QTableView::indicator:checked {{ background:{ACCENT}; border-color:{ACCENT}; }}
QHeaderView::section {{ background:{PANEL}; color:{MUTED}; border:0; border-right:1px solid {LINE};
    border-bottom:1px solid {LINE}; padding:6px 8px; }}
QTabWidget::pane {{ border:0; border-top:1px solid {LINE}; }}
QTabBar::tab {{ color:{MUTED}; background:{PANEL}; padding:9px 0; border-bottom:2px solid {LINE}; }}
QTabBar::tab:selected {{ color:white; background:#d32f2f; border-bottom-color:#d32f2f; font-weight:bold; }}
QProgressBar {{ background:{PANEL}; color:{TEXT}; border:1px solid {LINE}; border-radius:6px; text-align:center; }}
QProgressBar::chunk {{ background:#25f53a; border-radius:5px; }}
QSplitter::handle {{ background:{LINE}; width:1px; }}
QStatusBar {{ background:{PANEL}; color:{MUTED}; }}
QLabel#cover {{ background:{FIELD}; color:{MUTED}; border:1px solid {LINE}; border-radius:8px; }}
"""

def apply(app):
    app.setStyle("Fusion")
    p = QPalette()
    for role, c in [("Window", BG), ("WindowText", TEXT), ("Base", FIELD), ("AlternateBase", "#f7f8fa"),
                    ("Text", TEXT), ("Button", PANEL), ("ButtonText", TEXT), ("Highlight", "#dce6fb"),
                    ("HighlightedText", TEXT), ("ToolTipBase", PANEL), ("ToolTipText", TEXT),
                    ("PlaceholderText", MUTED)]:
        p.setColor(getattr(QPalette, role), QColor(c))
    app.setPalette(p); app.setStyleSheet(QSS)
