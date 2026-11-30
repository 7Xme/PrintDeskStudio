"""Application theme: palette, fonts and a single QSS stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Cascadia Mono"

BG = "#F1F4F8"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#F7F9FC"
SURFACE_SUNK = "#EDF1F6"
BORDER = "#DCE3EC"
BORDER_STRONG = "#C4CEDC"
TEXT = "#101828"
TEXT_MUTED = "#5B6B80"
TEXT_FAINT = "#8A97A8"
ACCENT = "#1D5BD6"
ACCENT_HOVER = "#1749AC"
ACCENT_SOFT = "#E8F0FE"
SUCCESS = "#0B7A53"
SUCCESS_SOFT = "#E6F5EE"
WARN = "#A85B07"
WARN_SOFT = "#FDF1E2"
DANGER = "#BE2A2A"
DANGER_SOFT = "#FCEBEB"
DARK = "#0B1220"

STYLESHEET = f"""
* {{
    font-family: "{FONT_FAMILY}";
    outline: none;
}}
QWidget {{
    color: {TEXT};
    font-size: 10pt;
}}
QMainWindow, QDialog {{
    background: {BG};
}}
QToolTip {{
    background: {DARK};
    color: #F8FAFC;
    border: 1px solid #1E293B;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 9pt;
}}

/* ---------------------------------------------------------------- header */
#AppHeader {{
    background: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
#BrandTitle {{
    font-size: 15pt;
    font-weight: 700;
    color: {TEXT};
}}
#BrandSub {{
    font-size: 9pt;
    color: {TEXT_MUTED};
}}
#BrandMark {{
    background: {ACCENT};
    border-radius: 11px;
}}

/* ------------------------------------------------------------------ tabs */
QTabWidget::pane {{
    border: none;
    background: transparent;
}}
QTabBar {{
    qproperty-drawBase: 0;
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_MUTED};
    padding: 9px 18px 10px 18px;
    margin-right: 4px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: 10.5pt;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}
QTabBar::tab:selected {{
    color: {ACCENT};
    border-bottom: 2px solid {ACCENT};
}}

/* ----------------------------------------------------------------- cards */
QFrame#Card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#CardFlat {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#HeaderRule {{
    background: {BORDER};
    max-height: 1px;
    border: none;
}}
QLabel#SectionTitle {{
    font-size: 10.5pt;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#Hint {{
    color: {TEXT_MUTED};
    font-size: 9pt;
}}
QLabel#Faint {{
    color: {TEXT_FAINT};
    font-size: 8.5pt;
}}
QLabel#Value {{
    font-weight: 600;
}}
QLabel#PageTitle {{
    font-size: 16pt;
    font-weight: 700;
}}

/* ------------------------------------------------------------------ pills */
QLabel#Pill {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 8.5pt;
    font-weight: 700;
}}
QLabel#PillMuted {{
    background: {SURFACE_SUNK};
    color: {TEXT_MUTED};
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QLabel#PillSuccess {{
    background: {SUCCESS_SOFT};
    color: {SUCCESS};
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 8.5pt;
    font-weight: 700;
}}
QLabel#PillMuted[kind="ok"] {{
    background: {SUCCESS_SOFT};
    color: {SUCCESS};
}}
QLabel#PillMuted[kind="warn"] {{
    background: {WARN_SOFT};
    color: {WARN};
}}

/* ----------------------------------------------------------------- inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 7px 9px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QPlainTextEdit:hover, QTextEdit:hover {{
    border-color: #A9B6C7;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled, QPlainTextEdit:disabled {{
    background: {SURFACE_SUNK};
    color: {TEXT_FAINT};
    border-color: {BORDER};
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {TEXT_MUTED};
    width: 0;
    height: 0;
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px;
    border: none;
    background: transparent;
}}

/* --------------------------------------------------------------- buttons */
QPushButton {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
    color: {TEXT};
}}
QPushButton:hover {{
    background: {SURFACE_ALT};
    border-color: #A9B6C7;
}}
QPushButton:pressed {{
    background: {SURFACE_SUNK};
}}
QPushButton:disabled {{
    background: {SURFACE_SUNK};
    color: {TEXT_FAINT};
    border-color: {BORDER};
}}
QPushButton[variant="primary"] {{
    background: {ACCENT};
    color: #FFFFFF;
    border: 1px solid {ACCENT};
}}
QPushButton[variant="primary"]:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton[variant="primary"]:disabled {{
    background: #A9BEEA;
    border-color: #A9BEEA;
    color: #F4F7FD;
}}
QPushButton[variant="danger"] {{
    background: {DANGER_SOFT};
    color: {DANGER};
    border: 1px solid #F3C9C9;
}}
QPushButton[variant="danger"]:hover {{
    background: #F9DEDE;
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {TEXT_MUTED};
    padding: 6px 9px;
}}
QPushButton[variant="ghost"]:hover {{
    background: {SURFACE_SUNK};
    color: {TEXT};
}}
QPushButton[variant="soft"] {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
    border: 1px solid #D3E1FA;
}}
QPushButton[variant="soft"]:hover {{
    background: #DCE8FC;
}}
QPushButton[segment="true"] {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 5px 10px;
    color: {TEXT_MUTED};
    font-weight: 600;
}}
QPushButton[segment="true"]:hover {{
    background: {SURFACE_SUNK};
}}
QPushButton[segment="true"]:checked {{
    background: {SURFACE};
    color: {ACCENT};
    border: 1px solid {BORDER};
}}
QPushButton#SegmentHost {{
    background: {SURFACE_SUNK};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}

/* -------------------------------------------------------------- checkbox */
QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {TEXT};
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 17px;
    height: 17px;
}}
QCheckBox::indicator:unchecked, QRadioButton::indicator:unchecked {{
    border: 1px solid {BORDER_STRONG};
    background: {SURFACE};
}}
QCheckBox::indicator:unchecked {{
    border-radius: 4px;
}}
QRadioButton::indicator:unchecked {{
    border-radius: 9px;
}}
QCheckBox::indicator:checked {{
    border: 1px solid {ACCENT};
    border-radius: 4px;
    background: {ACCENT};
    image: url(CHECK_ICON);
}}
QRadioButton::indicator:checked {{
    border: 5px solid {ACCENT};
    border-radius: 9px;
    background: {SURFACE};
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {TEXT_FAINT};
}}

/* --------------------------------------------------------------- progress */
QProgressBar {{
    background: {SURFACE_SUNK};
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 3px;
}}

/* --------------------------------------------------------------- scrolls */
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #C4CEDC;
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #A9B6C7;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #C4CEDC;
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* ------------------------------------------------------------ image cards */
QFrame#ImageCard {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#ImageCard:hover {{
    border-color: #A9B6C7;
    background: {SURFACE_ALT};
}}
QFrame#ImageCard[selected="true"] {{
    border: 2px solid {ACCENT};
    background: {ACCENT_SOFT};
}}
QFrame#ImageCard[focused="true"] {{
    border: 2px dashed {ACCENT};
}}
QFrame#ImageCard QLabel {{
    background: transparent;
}}

/* --------------------------------------------------------------- previews */
QFrame#PageThumb {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QFrame#PageThumb:hover {{
    border-color: {ACCENT};
}}
QFrame#PreviewPage {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 2px;
}}
QTextBrowser#DocPreview {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    padding: 0px;
}}

/* ------------------------------------------------------------------ misc */
QFrame#Banner {{
    border-radius: 10px;
    border: 1px solid {BORDER};
    background: {SURFACE_ALT};
}}
QFrame#Banner[kind="error"] {{
    background: {DANGER_SOFT};
    border-color: #F3C9C9;
}}
QFrame#Banner[kind="success"] {{
    background: {SUCCESS_SOFT};
    border-color: #BFE6D3;
}}
QFrame#Banner[kind="warning"] {{
    background: {WARN_SOFT};
    border-color: #F2D9B6;
}}
QFrame#Banner[kind="info"] {{
    background: {ACCENT_SOFT};
    border-color: #D3E1FA;
}}
QTextEdit#LogView {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    font-family: "{MONO_FAMILY}", Consolas, monospace;
    font-size: 8.5pt;
    color: {TEXT_MUTED};
    padding: 4px;
}}
QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}
QMenu {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 22px 6px 14px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background: {ACCENT_SOFT};
    color: {TEXT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 6px;
}}
QStatusBar {{
    background: {SURFACE};
    border-top: 1px solid {BORDER};
    color: {TEXT_MUTED};
    font-size: 9pt;
}}
QStatusBar::item {{
    border: none;
}}
QDialogButtonBox QPushButton {{
    min-width: 88px;
}}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 14px;
    padding: 12px;
    background: {SURFACE};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {TEXT_MUTED};
    font-weight: 600;
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")

    font = QFont(FONT_FAMILY, 10)
    font.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    app.setFont(font)

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE_ALT))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(DARK))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#F8FAFC"))
    app.setPalette(palette)

    from .icons import ensure_check_icon

    check_icon = ensure_check_icon().replace("\\", "/")
    app.setStyleSheet(STYLESHEET.replace("CHECK_ICON", check_icon))
