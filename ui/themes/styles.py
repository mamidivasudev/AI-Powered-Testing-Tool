"""Dark (default, matching mockup) and Light QSS themes for RecordOnce AI."""

DARK_QSS = """
QMainWindow, QWidget#RootWidget, QDialog, QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #0b1020;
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
    background-color: #0f1628;
}
QCheckBox::indicator:checked {
    background-color: #5b5ce6;
    border: 1px solid #818cf8;
}
QListWidget {
    background-color: #0f1628;
    color: #e2e8f0;
    border: 1px solid #24304d;
    border-radius: 6px;
    padding: 4px;
}
QComboBox QAbstractItemView {
    background-color: #0f1628;
    color: #f1f5f9;
    selection-background-color: #5b5ce6;
    border: 1px solid #273452;
}
QWidget#Sidebar {
    background-color: #090d1a;
    border-right: 1px solid #1e293b;
}
QPushButton#NavButton {
    background-color: transparent;
    color: #94a3b8;
    text-align: left;
    padding: 10px 16px;
    border-radius: 8px;
    border: none;
    font-weight: 500;
}
QPushButton#NavButton:hover {
    background-color: #151d33;
    color: #e2e8f0;
}
QPushButton#NavButton[active="true"] {
    background-color: #1a2342;
    color: #818cf8;
    font-weight: 600;
}
QFrame#Card {
    background-color: #131a2c;
    border: 1px solid #24304d;
    border-radius: 10px;
}
QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#CardLabel {
    font-size: 12px;
    color: #94a3b8;
    font-weight: 600;
}
QLabel#MetricValue {
    font-size: 22px;
    font-weight: 700;
    color: #f8fafc;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #0f1628;
    color: #f1f5f9;
    border: 1px solid #273452;
    border-radius: 6px;
    padding: 6px 10px;
}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus {
    border: 1px solid #6366f1;
}
QPushButton#PrimaryButton {
    background-color: #5b5ce6;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 10px 18px;
    font-weight: 600;
    font-size: 14px;
}
QPushButton#PrimaryButton:hover {
    background-color: #4f46e5;
}
QPushButton#PrimaryButton:disabled {
    background-color: #31365e;
    color: #94a3b8;
}
QPushButton#SecondaryButton {
    background-color: #1a2338;
    color: #e2e8f0;
    border: 1px solid #2d3b5c;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#SecondaryButton:hover {
    background-color: #24304d;
}
QPushButton#DangerButton {
    background-color: #7f1d1d;
    color: #fecaca;
    border: 1px solid #991b1b;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QTableWidget {
    background-color: #0f1628;
    color: #e2e8f0;
    gridline-color: #1e293b;
    border: 1px solid #24304d;
    border-radius: 8px;
}
QHeaderView::section {
    background-color: #162038;
    color: #cbd5e1;
    padding: 6px;
    border: none;
    font-weight: 600;
}
"""

LIGHT_QSS = """
QMainWindow, QWidget#RootWidget, QDialog {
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
    border-radius: 6px;
}
QWidget#Sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}
QPushButton#NavButton {
    background-color: transparent;
    color: #475569;
    text-align: left;
    padding: 10px 16px;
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
QFrame#Card {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
}
QLabel#PageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #0f172a;
}
QLabel#CardLabel {
    font-size: 12px;
    color: #64748b;
    font-weight: 600;
}
QLabel#MetricValue {
    font-size: 22px;
    font-weight: 700;
    color: #0f172a;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 10px;
}
QPushButton#PrimaryButton {
    background-color: #4f46e5;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 10px 18px;
    font-weight: 600;
    font-size: 14px;
}
QPushButton#SecondaryButton {
    background-color: #e2e8f0;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#DangerButton {
    background-color: #dc2626;
    color: #ffffff;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QTableWidget {
    background-color: #ffffff;
    color: #0f172a;
    gridline-color: #e2e8f0;
    border: 1px solid #cbd5e1;
}
QHeaderView::section {
    background-color: #f8fafc;
    color: #334155;
    padding: 6px;
    border: none;
    font-weight: 600;
}
"""
