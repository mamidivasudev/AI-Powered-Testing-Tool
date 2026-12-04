"""Lightweight inline SVG icon registry for RecordOnce AI (zero external icon deps)."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SVGS: dict[str, str] = {
    "robot": (
        '<rect x="5" y="7" width="14" height="11" rx="3" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M12 3v4M9 12h.01M15 12h.01M9 15h6M3 12h2M19 12h2" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "dashboard": (
        '<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z" '
        'stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
    ),
    "ai_testing": (
        '<path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
    ),
    "projects": (
        '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z" '
        'stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
    ),
    "test_cases": (
        '<rect x="4" y="3" width="16" height="18" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M8 8h8M8 12h8M8 16h5" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "test_suites": (
        '<path d="M12 3l9 5-9 5-9-5 9-5z" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
        '<path d="M3 12l9 5 9-5M3 16l9 5 9-5" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "test_data": (
        '<ellipse cx="12" cy="6" rx="8" ry="3" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M4 6v6c0 1.66 3.58 3 8 3s8-1.34 8-3V6M4 12v6c0 1.66 3.58 3 8 3s8-1.34 8-3v-6" '
        'stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "history": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M12 7v5l3 2" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "reports": (
        '<path d="M18 20V10M12 20V4M6 20v-6" stroke="{c}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "safety": (
        '<path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6l7-3z" '
        'stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
        '<path d="M9 12l2 2 4-4" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 '
        '2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 '
        '0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 '
        '0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 '
        '2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" '
        'stroke="{c}" stroke-width="1.6" fill="none"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M20 20l-3.5-3.5" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "filter": (
        '<path d="M3 5h18l-7 8v5l-4 2v-7L3 5z" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
    ),
    "refresh": (
        '<path d="M21 12a9 9 0 1 1-2.64-6.36" stroke="{c}" stroke-width="1.8" stroke-linecap="round" fill="none"/>'
        '<path d="M21 3v6h-6" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "plus": '<path d="M12 5v14M5 12h14" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "play": '<polygon points="6,4 20,12 6,20" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>',
    "pause": '<path d="M8 5v14M16 5v14" stroke="{c}" stroke-width="2.2" stroke-linecap="round"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>',
    "record": '<circle cx="12" cy="12" r="6" stroke="{c}" stroke-width="2" fill="none"/><circle cx="12" cy="12" r="2.5" fill="{c}"/>',
    "eye": (
        '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<circle cx="12" cy="12" r="3" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "eye_off": (
        '<path d="M3 3l18 18M10.58 10.58a2 2 0 0 0 2.84 2.84M9.88 5.09A9.77 9.77 0 0 1 12 5c6.5 0 10 7 10 7a16.8 16.8 0 0 1-3.16 4.19'
        'M6.61 6.61A16.8 16.8 0 0 0 2 12s3.5 7 10 7a9.74 9.74 0 0 0 5.39-1.61" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" fill="none"/>'
    ),
    "file_text": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M14 2v6h6M8 13h8M8 17h6" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "external_link": (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14L21 3" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "copy": (
        '<rect x="9" y="9" width="11" height="11" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "edit": (
        '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "trash": (
        '<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "key": (
        '<circle cx="7.5" cy="15.5" r="4.5" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M10.8 12.2L19 4m-3 3l2 2m-4 0l2 2" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "tag": (
        '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" '
        'stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
        '<circle cx="7" cy="7" r="1.5" fill="{c}"/>'
    ),
    "user": (
        '<circle cx="12" cy="8" r="4" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M4 20c0-4 3.6-6 8-6s8 2 8 6" stroke="{c}" stroke-width="1.8" stroke-linecap="round" fill="none"/>'
    ),
    "lock": (
        '<rect x="4" y="11" width="16" height="10" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M8 11V7a4 4 0 0 1 8 0v4" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "globe": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" stroke="{c}" stroke-width="1.6" fill="none"/>'
    ),
    "check_circle": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M8.5 12.5l2.5 2.5 4.5-5" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "x_circle": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M9 9l6 6M15 9l-6 6" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "alert_circle": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M12 8v5M12 16.5h.01" stroke="{c}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "hourglass": (
        '<path d="M6 3h12M6 21h12M8 3v4l4 5-4 5v4M16 3v4l-4 5 4 5v4" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "ban": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M5.6 5.6l12.8 12.8" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "calendar": (
        '<rect x="3" y="5" width="18" height="16" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M16 3v4M8 3v4M3 10h18" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "code": (
        '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "cpu": (
        '<rect x="6" y="6" width="12" height="12" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M12 7v5l3 2" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "thermometer": (
        '<path d="M14 14.76V5a2 2 0 1 0-4 0v9.76a4 4 0 1 0 4 0z" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "palette": (
        '<path d="M12 3a9 9 0 1 0 0 18h1.5a2 2 0 0 0 0-4H13a2 2 0 0 1 0-4h4a4 4 0 0 0 4-4 6 6 0 0 0-9-6z" '
        'stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "wifi": (
        '<path d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" fill="none"/>'
    ),
    "save": (
        '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M17 21v-8H7v8M7 3v5h8" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "upload": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
    ),
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "grid": (
        '<rect x="3" y="3" width="7" height="7" rx="1" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1" stroke="{c}" stroke-width="1.8" fill="none"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="9" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M12 16v-4M12 8h.01" stroke="{c}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "image": (
        '<rect x="3" y="4" width="18" height="16" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<circle cx="8.5" cy="9.5" r="1.5" fill="{c}"/>'
        '<path d="M21 16l-5-5-4 4-3-3-6 6" stroke="{c}" stroke-width="1.8" stroke-linejoin="round" fill="none"/>'
    ),
    "terminal": (
        '<rect x="3" y="4" width="18" height="16" rx="2" stroke="{c}" stroke-width="1.8" fill="none"/>'
        '<path d="M7 9l3 3-3 3M13 15h4" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
}


def svg_pixmap(name: str, color: str = "#cbd5e1", size: int = 18) -> QPixmap:
    """Render an inline SVG icon by name into a crisp QPixmap."""
    body = _SVGS.get(name, _SVGS["info"]).format(c=color)
    svg_xml = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    renderer.render(painter)
    painter.end()
    return pm


def svg_icon(name: str, color: str = "#cbd5e1", size: int = 18) -> QIcon:
    """Return a QIcon rendered from the inline SVG registry."""
    return QIcon(svg_pixmap(name, color=color, size=size))
