"""Always-on-top dark navy Trisha Voice Typing pill overlay for Windows 11.

Exact visual design matching the Chrome extension:
  - Glowing Trisha orb with heartbeat idle blink & voice-reactive 28 crisp white radial bars
  - Status label: Ready… / Listening… / Working… / Muted / Off
  - Optional live spoken caption ("You: ...")
  - Copy button (copies last spoken phrase) + crisp white Stop/Mute button
  - Draggable anywhere on screen (remembers position)
  - Win32 WS_EX_NOACTIVATE so clicking it NEVER steals cursor focus from your typing box!
"""
from __future__ import annotations

import math
import sys
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from .config import resource_path

BG_COLOR = QColor(11, 18, 32, 240)
BORDER_COLOR = QColor(255, 255, 255, 58)
GLOW_HEX = {
    "idle": "#4F46E5",
    "listening": "#DC2626",
    "typing": "#2563EB",
    "muted": "#64748B",
    "off": "#4B5563",
    "warning": "#F59E0B",
}


class TrishaPill(QWidget):
    toggle_mute_clicked = Signal()
    copy_clicked = Signal()
    context_menu_requested = Signal(object)
    position_saved = Signal(int, int)

    H = 60
    ORB = 44

    def __init__(self, position: str = "top", custom_xy: tuple[int, int] | None = None):
        super().__init__(
            None,
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        orb_file = resource_path("assets/orb.png")
        self._orb = QPixmap(str(orb_file)) if orb_file.exists() else QPixmap()

        self._label_font = QFont("Segoe UI", 12, QFont.DemiBold)
        self._detail_font = QFont("Segoe UI", 10)
        self._mode = "idle"
        self._text = "Ready…"
        self._detail = ""
        self._show_copy = False
        self._position_pref = position
        self._custom_xy = custom_xy

        self._level = 0.0
        self._phase = 0.0
        self._t = 0.0
        self._drag_offset: QPointF | None = None
        self._dragged = False
        self._stop_rect = QRectF()
        self._copy_rect = QRectF()

        self._anim = QTimer(self, interval=33, timeout=self._tick)
        self._reset_timer = QTimer(self, singleShot=True, timeout=self._on_reset_flash)
        self._copy_flash = False

        self._relayout()
        self._anim.start()

    def showEvent(self, event):
        super().showEvent(event)
        # Apply Win32 WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW so clicking never steals focus!
        if sys.platform == "win32":
            try:
                import ctypes
                GWL_EXSTYLE = -20
                WS_EX_NOACTIVATE = 0x08000000
                WS_EX_TOPMOST = 0x00000008
                WS_EX_TOOLWINDOW = 0x00000080
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW)
            except Exception:
                pass

    def set_state(self, mode: str, text: str, detail: str = "", show_copy: bool = False) -> None:
        self._mode = mode if mode in GLOW_HEX else "idle"
        self._text = (text or "")[:34]
        self._detail = (detail or "").strip()[:140]
        self._show_copy = bool(show_copy)
        self._relayout()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()

    def set_level(self, val: float) -> None:
        self._level = max(float(val), self._level * 0.62)

    def flash_copied(self) -> None:
        self._copy_flash = True
        self._reset_timer.start(1300)
        self.update()

    def apply_position(self, position: str, custom_xy: tuple[int, int] | None = None) -> None:
        self._position_pref = position
        self._custom_xy = custom_xy
        self._relayout()

    def _on_reset_flash(self) -> None:
        self._copy_flash = False
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.09) % (2 * math.pi)
        self._t += 0.033
        self._level *= 0.86
        if self.isVisible():
            self.update()

    def _relayout(self) -> None:
        fm_l = QFontMetrics(self._label_font)
        label_w = max(72, fm_l.horizontalAdvance(self._text))
        copy_w = 50 if self._show_copy else 0
        pill_w = 60 + 10 + label_w + (8 + copy_w if copy_w else 0) + 10 + 30 + 12

        detail_h = 0
        w = pill_w
        if self._detail:
            fm_d = QFontMetrics(self._detail_font)
            w = max(w, min(520, fm_d.horizontalAdvance(self._detail) + 32))
            br = fm_d.boundingRect(QRect(0, 0, w - 32, 200), Qt.TextWordWrap, self._detail)
            detail_h = br.height() + 14

        h = self.H + detail_h
        self._stop_rect = QRectF(w - 12 - 30, (self.H - 30) / 2, 30, 30)
        self._copy_rect = (
            QRectF(self._stop_rect.left() - 8 - 50, (self.H - 24) / 2, 50, 24)
            if self._show_copy
            else QRectF()
        )

        screen = QApplication.primaryScreen().availableGeometry()
        if self._position_pref == "custom" and self._custom_xy:
            x = max(screen.left(), min(screen.right() - w, int(self._custom_xy[0])))
            y = max(screen.top(), min(screen.bottom() - h, int(self._custom_xy[1])))
        elif self._position_pref == "corner":
            x = screen.right() - w - 20
            y = screen.bottom() - h - 20
        else:
            x = screen.center().x() - w // 2
            y = screen.top() + 16
        self.setGeometry(x, y, w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        w, h = self.width(), self.height()
        radius = 30 if not self._detail else 22
        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(1, 1, w - 2, h - 2), radius, radius)
        p.fillPath(bg_path, QBrush(BG_COLOR))
        p.setPen(QPen(BORDER_COLOR, 1.3))
        p.drawPath(bg_path)

        # Heartbeat idle pulse + live equalizer glow
        cx, cy = 31.0, self.H / 2.0
        rad = self.ORB / 2.0
        t = self._t % 1.15
        beat = math.exp(-((t - 0.10) / 0.06) ** 2) + 0.6 * math.exp(-((t - 0.32) / 0.07) ** 2)

        glow_hex = GLOW_HEX.get(self._mode, "#4F46E5")
        glow = QColor(glow_hex)
        if self._mode == "listening":
            pulse = 1.0 + 0.04 * math.sin(self._phase * 2) + 0.08 * self._level
            glow_a = min(240, int(130 + 110 * self._level))
        elif self._mode == "typing":
            pulse = 1.0 + 0.05 * math.sin(self._phase * 2.2) + 0.06 * self._level
            glow_a = min(240, int(130 + 100 * self._level))
        elif self._mode in ("muted", "off"):
            pulse = 1.0
            glow_a = 48
        else:
            pulse = 1.0 + 0.05 * beat
            glow_a = int(75 + 115 * beat)

        rg = QRadialGradient(QPointF(cx, cy), rad * 1.48 * pulse)
        glow_c = QColor(glow)
        glow_c.setAlpha(glow_a)
        glow_0 = QColor(glow)
        glow_0.setAlpha(0)
        rg.setColorAt(0.45, glow_c)
        rg.setColorAt(1.0, glow_0)
        p.setBrush(rg)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), rad * 1.48 * pulse, rad * 1.48 * pulse)

        # 28 crisp white radial equalizer ticks
        if self._mode not in ("muted", "off"):
            bars = 28
            p.setPen(QPen(QColor(255, 255, 255, 232), 2.0, Qt.SolidLine, Qt.RoundCap))
            for i in range(bars):
                ang = (2 * math.pi * i) / bars
                wobble = 0.5 + 0.5 * math.sin(i * 1.9 + self._phase * 3.8)
                amp = (
                    max(0.28 * wobble, self._level)
                    if self._mode in ("listening", "typing")
                    else 0.16 * wobble
                )
                ln = 2.4 + 6.0 * amp
                r0 = rad * pulse + 3.0
                x1 = cx + r0 * math.cos(ang)
                y1 = cy + r0 * math.sin(ang)
                x2 = cx + (r0 + ln) * math.cos(ang)
                y2 = cy + (r0 + ln) * math.sin(ang)
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Circular clipped Trisha orb
        sz = rad * 2.0 * pulse
        p.save()
        clip = QPainterPath()
        clip.addEllipse(QRectF(cx - sz / 2, cy - sz / 2, sz, sz))
        p.setClipPath(clip)
        if self._mode in ("muted", "off"):
            p.setOpacity(0.45)
        if not self._orb.isNull():
            p.drawPixmap(QRectF(cx - sz / 2, cy - sz / 2, sz, sz), self._orb, QRectF(self._orb.rect()))
        else:
            p.fillPath(clip, QBrush(glow))
        p.restore()

        # Status text
        p.setFont(self._label_font)
        p.setPen(QColor(255, 255, 255, 245))
        text_right = self._copy_rect.left() - 6 if self._show_copy else self._stop_rect.left() - 8
        p.drawText(QRectF(62, 0, max(40, text_right - 62), self.H), Qt.AlignVCenter | Qt.AlignLeft, self._text)

        # Copy chip
        if self._show_copy:
            c_path = QPainterPath()
            c_path.addRoundedRect(self._copy_rect, 12, 12)
            p.fillPath(c_path, QBrush(QColor(16, 185, 129, 210) if self._copy_flash else QColor(255, 255, 255, 28)))
            p.setPen(QColor(255, 255, 255, 235))
            f_small = QFont("Segoe UI", 9, QFont.DemiBold)
            p.setFont(f_small)
            p.drawText(self._copy_rect, Qt.AlignCenter, "Copied" if self._copy_flash else "Copy")

        # Crisp white Stop / Mute circle button
        is_muted = self._mode in ("muted", "off")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EF4444") if is_muted else QColor("#FFFFFF"))
        p.drawEllipse(self._stop_rect)
        sq_cx, sq_cy = self._stop_rect.center().x(), self._stop_rect.center().y()
        if is_muted:
            # Tiny play triangle (resume)
            tri = QPainterPath()
            tri.moveTo(sq_cx - 3.5, sq_cy - 5)
            tri.lineTo(sq_cx + 5, sq_cy)
            tri.lineTo(sq_cx - 3.5, sq_cy + 5)
            tri.closeSubpath()
            p.setBrush(QColor("#FFFFFF"))
            p.drawPath(tri)
        else:
            # Crisp dark navy stop square
            p.setBrush(QColor("#0B1220"))
            p.drawRoundedRect(QRectF(sq_cx - 4.5, sq_cy - 4.5, 9, 9), 2, 2)

        # Optional live spoken caption
        if self._detail:
            p.setFont(self._detail_font)
            p.setPen(QColor(203, 213, 225, 235))
            p.drawText(
                QRect(16, self.H - 4, w - 32, h - self.H),
                Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop,
                self._detail,
            )

    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.context_menu_requested.emit(ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position()
        if self._stop_rect.contains(pos):
            self.toggle_mute_clicked.emit()
            return
        if self._show_copy and self._copy_rect.contains(pos):
            self.copy_clicked.emit()
            return
        self._drag_offset = ev.globalPosition() - self.frameGeometry().topLeft()
        self._dragged = False

    def mouseMoveEvent(self, ev):
        if self._drag_offset is None:
            return
        self._dragged = True
        dest = ev.globalPosition() - self._drag_offset
        self.move(int(dest.x()), int(dest.y()))

    def mouseReleaseEvent(self, _ev):
        if self._drag_offset is not None and self._dragged:
            pt = self.frameGeometry().topLeft()
            self._position_pref = "custom"
            self._custom_xy = (pt.x(), pt.y())
            self.position_saved.emit(pt.x(), pt.y())
        self._drag_offset = None
        self._dragged = False
