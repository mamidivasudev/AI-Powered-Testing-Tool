"""Reusable card, header, KPI, status pill, chart, and approval dialog widgets."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.approvals.intervention import InterventionOutcome, InterventionRequest
from core.models import ApprovalDecision, ApprovalRequest
from ui.themes.icons import svg_pixmap


def make_card(
    label_text: str = "",
    parent: QWidget | None = None,
    icon_name: str | None = None,
) -> tuple[QFrame, QVBoxLayout]:
    """Create a styled rounded card frame with an optional icon + header label."""
    card = QFrame(parent)
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(8)
    if label_text:
        if icon_name:
            hdr = QHBoxLayout()
            hdr.setSpacing(8)
            ic = QLabel()
            ic.setPixmap(svg_pixmap(icon_name, "#a78bfa", 16))
            lbl = QLabel(label_text)
            lbl.setObjectName("CardTitle")
            hdr.addWidget(ic)
            hdr.addWidget(lbl)
            hdr.addStretch()
            layout.addLayout(hdr)
        else:
            lbl = QLabel(label_text)
            lbl.setObjectName("CardLabel")
            layout.addWidget(lbl)
    return card, layout


def make_page_header(
    title_text: str,
    subtitle_text: str = "",
    icon_name: str = "dashboard",
    right_widgets: list[QWidget] | None = None,
) -> QHBoxLayout:
    """Create the top page header bar with icon, title, subtitle, and right-aligned actions."""
    row = QHBoxLayout()
    row.setSpacing(12)

    icon_box = QFrame()
    icon_box.setFixedSize(40, 40)
    icon_box.setStyleSheet(
        "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #312e81, stop:1 #1e1b4b);"
        "border: 1px solid #4c1d95; border-radius: 10px;"
    )
    ib_lay = QVBoxLayout(icon_box)
    ib_lay.setContentsMargins(0, 0, 0, 0)
    ib_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ic_lbl = QLabel()
    ic_lbl.setPixmap(svg_pixmap(icon_name, "#c4b5fd", 20))
    ib_lay.addWidget(ic_lbl)
    row.addWidget(icon_box)

    text_col = QVBoxLayout()
    text_col.setSpacing(1)
    title = QLabel(title_text)
    title.setObjectName("PageTitle")
    text_col.addWidget(title)
    if subtitle_text:
        sub = QLabel(subtitle_text)
        sub.setObjectName("PageSubtitle")
        text_col.addWidget(sub)
    row.addLayout(text_col)
    row.addStretch()

    if right_widgets:
        for w in right_widgets:
            row.addWidget(w)
    return row


_KPI_ICON_COLORS: dict[str, tuple[str, str]] = {
    "purple": ("#4f46e5", "#c4b5fd"),
    "green": ("#059669", "#6ee7b7"),
    "red": ("#be123c", "#fda4af"),
    "amber": ("#b45309", "#fcd34d"),
    "blue": ("#0284c7", "#7dd3fc"),
    "slate": ("#475569", "#cbd5e1"),
}


def make_kpi_card(
    label_text: str,
    value: str = "0",
    icon_name: str = "play",
    variant: str = "purple",
) -> tuple[QFrame, QLabel]:
    """Create a gradient-tinted KPI card matching the reference screens."""
    card = QFrame()
    card.setObjectName("KpiCard")
    card.setProperty("variant", variant)
    lay = QHBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(12)

    bg_hex, fg_hex = _KPI_ICON_COLORS.get(variant, ("#4f46e5", "#c4b5fd"))
    badge = QFrame()
    badge.setFixedSize(40, 40)
    badge.setStyleSheet(f"background-color: {bg_hex}; border-radius: 10px; border: none;")
    b_lay = QVBoxLayout(badge)
    b_lay.setContentsMargins(0, 0, 0, 0)
    b_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ic = QLabel()
    ic.setPixmap(svg_pixmap(icon_name, "#ffffff" if variant != "slate" else fg_hex, 20))
    b_lay.addWidget(ic)
    lay.addWidget(badge)

    col = QVBoxLayout()
    col.setSpacing(2)
    lbl = QLabel(label_text)
    lbl.setObjectName("CardLabel")
    val_lbl = QLabel(value)
    val_lbl.setObjectName("MetricValue")
    col.addWidget(lbl)
    col.addWidget(val_lbl)
    lay.addLayout(col, stretch=1)
    return card, val_lbl


def make_status_pill(status_text: str) -> QWidget:
    """Create a centered colored pill badge for table cells and status indicators."""
    norm = status_text.strip().upper()
    if norm in ("PASS", "PASSED", "ONLINE", "ACTIVE", "READY"):
        prop = "PASS"
    elif norm in ("FAIL", "FAILED"):
        prop = "FAIL"
    elif norm in ("ERROR", "OFFLINE"):
        prop = "ERROR"
    elif norm == "INCOMPLETE":
        prop = "INCOMPLETE"
    elif norm == "BLOCKED":
        prop = "BLOCKED"
    elif norm.startswith("V") and norm[1:].isdigit():
        prop = "VERSION"
    else:
        prop = "NONE"

    wrap = QWidget()
    lay = QHBoxLayout(wrap)
    lay.setContentsMargins(4, 2, 4, 2)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    pill = QLabel(status_text)
    pill.setObjectName("StatusPill")
    pill.setProperty("status", prop)
    pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(pill)
    return wrap


def make_icon_input(
    widget: QWidget,
    icon_name: str,
    trailing_widget: QWidget | None = None,
    icon_color: str = "#94a3b8",
) -> QFrame:
    """Wrap a QLineEdit or QComboBox inside a dark container with a leading SVG icon."""
    box = QFrame()
    box.setObjectName("InputContainer")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(10, 3, 8, 3)
    lay.setSpacing(8)

    ic = QLabel()
    ic.setPixmap(svg_pixmap(icon_name, icon_color, 16))
    lay.addWidget(ic)

    if isinstance(widget, QLineEdit):
        widget.setObjectName("InnerInput")
    elif isinstance(widget, QComboBox):
        widget.setObjectName("InnerCombo")
    lay.addWidget(widget, stretch=1)

    if trailing_widget is not None:
        lay.addWidget(trailing_widget)
    return box


class SidebarWidget(QWidget):
    """Left navigation sidebar with subtle bottom-left purple wave glow."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        grad = QLinearGradient(0, h - 160, w, h)
        grad.setColorAt(0.0, QColor(124, 58, 237, 70))
        grad.setColorAt(0.5, QColor(79, 70, 229, 45))
        grad.setColorAt(1.0, QColor(15, 23, 42, 0))

        path = QPainterPath()
        path.moveTo(0, h - 110)
        path.cubicTo(w * 0.35, h - 160, w * 0.65, h - 40, w, h - 90)
        path.lineTo(w, h)
        path.lineTo(0, h)
        path.closeSubpath()
        p.fillPath(path, grad)

        stroke_pen = QPen(QColor(139, 92, 246, 90), 2.0)
        p.setPen(stroke_pen)
        wave = QPainterPath()
        wave.moveTo(0, h - 110)
        wave.cubicTo(w * 0.35, h - 160, w * 0.65, h - 40, w, h - 90)
        p.drawPath(wave)
        p.end()


class DonutChartWidget(QWidget):
    """Lightweight QPainter donut ring chart for Dashboard Success Rate."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rate = 0.0
        self.setMinimumSize(130, 120)

    def set_rate(self, rate_percent: float) -> None:
        self._rate = max(0.0, min(100.0, float(rate_percent)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 18
        if side < 40:
            p.end()
            return
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

        # Track ring
        track_pen = QPen(QColor("#232a4f"), 12, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawArc(rect, 0, 360 * 16)

        # Active arc
        if self._rate > 0:
            arc_pen = QPen(QColor("#10b981"), 12, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            span = int(-360 * (self._rate / 100.0) * 16)
            p.drawArc(rect, 90 * 16, span)

        # Center percentage text
        p.setPen(QColor("#f8fafc"))
        font = p.font()
        font.setPointSize(14)
        font.setBold(True)
        p.setFont(font)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{self._rate:.0f}%")
        p.end()


class SparklineWidget(QWidget):
    """Lightweight QPainter smooth curve sparkline for Avg Duration."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._values: list[float] = [2.4, 3.1, 2.8, 3.6, 3.0, 3.4]
        self.setMinimumHeight(72)

    def set_values(self, values: list[float]) -> None:
        self._values = values if len(values) >= 2 else [0.0, 0.0]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        vals = self._values
        mn, mx = min(vals), max(vals)
        span = (mx - mn) or 1.0
        pad_x, pad_y = 8.0, 10.0
        pts = []
        for i, v in enumerate(vals):
            x = pad_x + (w - 2 * pad_x) * (i / max(1, len(vals) - 1))
            y = h - pad_y - ((v - mn) / span) * (h - 2 * pad_y)
            pts.append((x, y))

        path = QPainterPath()
        path.moveTo(pts[0][0], pts[0][1])
        for i in range(1, len(pts)):
            cx = (pts[i - 1][0] + pts[i][0]) / 2.0
            path.cubicTo(cx, pts[i - 1][1], cx, pts[i][1], pts[i][0], pts[i][1])

        fill_path = QPainterPath(path)
        fill_path.lineTo(pts[-1][0], h)
        fill_path.lineTo(pts[0][0], h)
        fill_path.closeSubpath()

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(99, 102, 241, 110))
        grad.setColorAt(1.0, QColor(99, 102, 241, 5))
        p.fillPath(fill_path, grad)

        pen = QPen(QColor("#818cf8"), 2.2)
        p.setPen(pen)
        p.drawPath(path)
        p.end()


class ApprovalDialog(QDialog):
    """Per-action human approval modal (Section 22)."""

    def __init__(self, req: ApprovalRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Human Approval Required — RecordOnce AI")
        self.setMinimumWidth(520)
        self.decision = ApprovalDecision.REJECT

        root = QVBoxLayout(self)
        root.setSpacing(10)

        title = QLabel("Sensitive Action Requires Your Approval")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        details = [
            ("Proposed Action", req.proposed_action),
            ("Target Application", req.target_application),
            ("Target Element / Endpoint", req.target_element_or_endpoint),
            ("Expected Effect", req.expected_effect),
            ("Reason", req.reason_for_action),
            ("Potential Risk", req.potential_risk),
        ]
        if req.affected_record:
            details.append(("Affected Record", req.affected_record))

        for k, v in details:
            row = QLabel(f"<b>{k}:</b> {v}")
            row.setWordWrap(True)
            root.addWidget(row)

        btn_row = QHBoxLayout()
        approve_btn = QPushButton("Approve Once")
        approve_btn.setObjectName("PrimaryButton")
        reject_btn = QPushButton("Reject")
        reject_btn.setObjectName("SecondaryButton")
        stop_btn = QPushButton("Stop Execution")
        stop_btn.setObjectName("DangerButton")

        approve_btn.clicked.connect(lambda: self._choose(ApprovalDecision.APPROVE_ONCE))
        reject_btn.clicked.connect(lambda: self._choose(ApprovalDecision.REJECT))
        stop_btn.clicked.connect(lambda: self._choose(ApprovalDecision.STOP))

        btn_row.addWidget(approve_btn)
        btn_row.addWidget(reject_btn)
        btn_row.addWidget(stop_btn)
        root.addLayout(btn_row)

    def _choose(self, decision: ApprovalDecision) -> None:
        self.decision = decision
        self.accept()


class InterventionDialog(QDialog):
    """Modal notifying the user to complete CAPTCHA / OTP / MFA in the controlled browser."""

    def __init__(self, req: InterventionRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Human Intervention Required ({req.intervention_type.value})")
        self.setMinimumWidth(520)
        self.outcome = InterventionOutcome.CANCELLED

        root = QVBoxLayout(self)
        root.setSpacing(10)

        title = QLabel(f"Manual Verification Required: {req.intervention_type.value}")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        msg = QLabel(
            f"<b>URL:</b> {req.url}<br>"
            f"<b>Details:</b> {req.reason}<br><br>"
            "Please complete the verification directly in the controlled Chromium browser window, "
            "then click <b>Resume After Verification</b>."
        )
        msg.setWordWrap(True)
        root.addWidget(msg)

        btn_row = QHBoxLayout()
        resume_btn = QPushButton("Resume After Verification")
        resume_btn.setObjectName("PrimaryButton")
        cancel_btn = QPushButton("Cancel / Block")
        cancel_btn.setObjectName("DangerButton")

        resume_btn.clicked.connect(lambda: self._choose(InterventionOutcome.COMPLETED))
        cancel_btn.clicked.connect(lambda: self._choose(InterventionOutcome.CANCELLED))
        btn_row.addWidget(resume_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _choose(self, outcome: InterventionOutcome) -> None:
        self.outcome = outcome
        self.accept()
