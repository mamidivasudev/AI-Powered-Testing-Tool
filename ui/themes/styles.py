"""Dark (default, matching 10 reference screens) and Light QSS themes for RecordOnce AI."""

from pathlib import Path

_CHECK_SVG = (Path(__file__).resolve().parent / "check.svg").as_posix()

DARK_QSS = """
QMainWindow, QWidget#RootWidget, QDialog, QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #0b0e1f;
    color: #e2e8f0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QLabel, QCheckBox, QRadioButton {
    color: #e2e8f0;
    background-color: transparent;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #475569;
    background-color: #0d1126;
}
QCheckBox::indicator:checked {
    background-color: #6d28d9;
    border: 1px solid #8b5cf6;
    image: url(__CHECK_SVG__);
}
QListWidget {
    background-color: #0d1126;
    color: #e2e8f0;
    border: 1px solid #252d54;
    border-radius: 8px;
    padding: 4px;
}
QListWidget::item {
    padding: 7px 10px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background-color: #252b54;
    color: #ffffff;
}
QComboBox QAbstractItemView {
    background-color: #0d1126;
    color: #f1f5f9;
    selection-background-color: #5b21b6;
    border: 1px solid #2b3566;
}

/* Sidebar */
QWidget#Sidebar {
    background-color: #080a18;
    border-right: 1px solid #1b2142;
}
QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#BrandSubtitle {
    font-size: 10px;
    color: #94a3b8;
}
QPushButton#NavButton {
    background-color: transparent;
    color: #94a3b8;
    text-align: left;
    padding: 9px 14px;
    border-radius: 8px;
    border: none;
    font-weight: 500;
    font-size: 13px;
}
QPushButton#NavButton:hover {
    background-color: #151a36;
    color: #e2e8f0;
}
QPushButton#NavButton[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #4f46e5);
    color: #ffffff;
    font-weight: 600;
}

/* Headers & Typography */
QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#PageSubtitle {
    font-size: 12px;
    color: #94a3b8;
}
QLabel#CardLabel {
    font-size: 12px;
    color: #94a3b8;
    font-weight: 600;
}
QLabel#CardTitle {
    font-size: 14px;
    color: #f1f5f9;
    font-weight: 600;
}
QLabel#MetricValue {
    font-size: 24px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#MutedText {
    font-size: 12px;
    color: #94a3b8;
}

/* Cards */
QFrame#Card {
    background-color: #11152c;
    border: 1px solid #232a4f;
    border-radius: 12px;
}
QFrame#SubCard {
    background-color: #151a36;
    border: 1px solid #27305c;
    border-radius: 10px;
}

/* Gradient KPI Cards */
QFrame#KpiCard {
    border-radius: 12px;
}
QFrame#KpiCard[variant="purple"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d1b4b, stop:1 #131633);
    border: 1px solid #4338ca;
}
QFrame#KpiCard[variant="green"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0d2b2b, stop:1 #11192e);
    border: 1px solid #059669;
}
QFrame#KpiCard[variant="red"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #35142b, stop:1 #16142c);
    border: 1px solid #be123c;
}
QFrame#KpiCard[variant="amber"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #332314, stop:1 #17162b);
    border: 1px solid #b45309;
}
QFrame#KpiCard[variant="blue"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0e2444, stop:1 #12172f);
    border: 1px solid #0284c7;
}
QFrame#KpiCard[variant="slate"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1f243d, stop:1 #13162b);
    border: 1px solid #475569;
}

/* Inputs & Icon-prefixed containers */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #0d1126;
    color: #f1f5f9;
    border: 1px solid #252d54;
    border-radius: 8px;
    padding: 6px 10px;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #7c3aed;
}
QFrame#InputContainer {
    background-color: #0d1126;
    border: 1px solid #252d54;
    border-radius: 8px;
}
QLineEdit#InnerInput, QComboBox#InnerCombo {
    background-color: transparent;
    border: none;
    padding: 4px 2px;
    color: #f1f5f9;
}

/* Buttons */
QPushButton#PrimaryButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #4f46e5);
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 9px 18px;
    font-weight: 600;
    font-size: 13px;
}
QPushButton#PrimaryButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8b5cf6, stop:1 #6366f1);
}
QPushButton#PrimaryButton:disabled {
    background: #2b2f54;
    color: #64748b;
}
QPushButton#SecondaryButton {
    background-color: #161b36;
    color: #e2e8f0;
    border: 1px solid #2b3461;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#SecondaryButton:hover {
    background-color: #1f274a;
    border: 1px solid #434f8a;
}
QPushButton#OutlinePurpleButton {
    background-color: #17133a;
    color: #ddd6fe;
    border: 1px solid #6d28d9;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton#OutlinePurpleButton:hover {
    background-color: #261d5c;
}
QPushButton#DangerButton {
    background-color: #4c1d2e;
    color: #fecdd3;
    border: 1px solid #be123c;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#DangerButton:hover {
    background-color: #6b213b;
}
QPushButton#DangerButton:disabled {
    background-color: #261824;
    color: #64748b;
    border: 1px solid #3f2232;
}
QPushButton#TabButton {
    background-color: #151a36;
    color: #94a3b8;
    border: 1px solid #252d54;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton#TabButton[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #4f46e5);
    color: #ffffff;
    border: none;
}
QPushButton#IconButton {
    background-color: transparent;
    border: none;
    padding: 4px;
    border-radius: 6px;
}
QPushButton#IconButton:hover {
    background-color: #1f274a;
}

/* Tables */
QTableWidget {
    background-color: #0d1126;
    color: #e2e8f0;
    gridline-color: #1a2142;
    border: 1px solid #232a4f;
    border-radius: 8px;
    selection-background-color: #252b54;
    selection-color: #ffffff;
}
QTableWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #181f3d;
}
QHeaderView::section {
    background-color: #181d3d;
    color: #cbd5e1;
    padding: 8px;
    border: none;
    border-bottom: 1px solid #27305c;
    font-weight: 600;
}

/* Status Pills */
QLabel#StatusPill {
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#StatusPill[status="PASS"], QLabel#StatusPill[status="ACTIVE"], QLabel#StatusPill[status="ONLINE"], QLabel#StatusPill[status="READY"] {
    background-color: #064e3b;
    color: #6ee7b7;
    border: 1px solid #059669;
}
QLabel#StatusPill[status="FAIL"], QLabel#StatusPill[status="ERROR"], QLabel#StatusPill[status="OFFLINE"] {
    background-color: #4c1d2e;
    color: #fda4af;
    border: 1px solid #e11d48;
}
QLabel#StatusPill[status="INCOMPLETE"] {
    background-color: #45270b;
    color: #fcd34d;
    border: 1px solid #d97706;
}
QLabel#StatusPill[status="BLOCKED"] {
    background-color: #0c3559;
    color: #7dd3fc;
    border: 1px solid #0284c7;
}
QLabel#StatusPill[status="CANCELLED"], QLabel#StatusPill[status="NONE"] {
    background-color: #1e293b;
    color: #94a3b8;
    border: 1px solid #475569;
}
QLabel#StatusPill[status="VERSION"] {
    background-color: #2e1065;
    color: #c4b5fd;
    border: 1px solid #7c3aed;
}

QTabWidget::pane {
    border: 1px solid #232a4f;
    border-radius: 8px;
    background-color: #11152c;
}
QTabBar::tab {
    background-color: #151a36;
    color: #94a3b8;
    padding: 7px 16px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #5b21b6;
    color: #ffffff;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #0b0e1f;
    width: 8px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: #27305c;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
""".replace("__CHECK_SVG__", _CHECK_SVG)

LIGHT_QSS = """
QMainWindow, QWidget#RootWidget, QDialog, QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #f1f5f9;
    color: #0f172a;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QLabel, QCheckBox, QRadioButton {
    color: #0f172a;
    background-color: transparent;
}
QListWidget {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
}
QWidget#Sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}
QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #0f172a;
}
QLabel#BrandSubtitle {
    font-size: 10px;
    color: #64748b;
}
QPushButton#NavButton {
    background-color: transparent;
    color: #475569;
    text-align: left;
    padding: 9px 14px;
    border-radius: 8px;
    border: none;
    font-weight: 500;
}
QPushButton#NavButton:hover {
    background-color: #f1f5f9;
    color: #0f172a;
}
QPushButton#NavButton[active="true"] {
    background-color: #eef2ff;
    color: #4f46e5;
    font-weight: 600;
}
QFrame#Card, QFrame#SubCard, QFrame#KpiCard {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 12px;
}
QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #0f172a;
}
QLabel#PageSubtitle, QLabel#CardLabel, QLabel#MutedText {
    font-size: 12px;
    color: #64748b;
    font-weight: 600;
}
QLabel#CardTitle {
    font-size: 14px;
    color: #0f172a;
    font-weight: 600;
}
QLabel#MetricValue {
    font-size: 24px;
    font-weight: 700;
    color: #0f172a;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 6px 10px;
}
QFrame#InputContainer {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
}
QLineEdit#InnerInput, QComboBox#InnerCombo {
    background-color: transparent;
    border: none;
    padding: 4px 2px;
    color: #0f172a;
}
QPushButton#PrimaryButton {
    background-color: #4f46e5;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 9px 18px;
    font-weight: 600;
}
QPushButton#SecondaryButton, QPushButton#OutlinePurpleButton, QPushButton#TabButton {
    background-color: #e2e8f0;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#TabButton[active="true"] {
    background-color: #4f46e5;
    color: #ffffff;
}
QPushButton#DangerButton {
    background-color: #fee2e2;
    color: #991b1b;
    border: 1px solid #fca5a5;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QTableWidget {
    background-color: #ffffff;
    color: #0f172a;
    gridline-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
}
QHeaderView::section {
    background-color: #f8fafc;
    color: #334155;
    padding: 8px;
    border: none;
    font-weight: 600;
}
"""
