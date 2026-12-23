"""Trisha Voice Typing for Windows 11 — System Tray + Always-On Pill Entrypoint.

Free Google Speech (NO API KEY needed!), cursor-only Unicode typing across ALL Windows 11 apps,
auto-clipboard copy, global hotkeys (Alt+Shift+V / Alt+Shift+M), and clean System Tray menu.
"""
from __future__ import annotations

import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QMenu,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
)

from . import APP_NAME, __version__
from .caret import CaretMonitor
from .config import load_config, resource_path, save_config
from .hotkeys import GlobalHotkeys
from .overlay import TrishaPill
from .speech import FreeSpeechEngine
from .typer import copy_to_clipboard, deliver_text, format_transcript


class Bridge(QObject):
    """Thread-safe signal bridge from background mic/caret/hotkey threads to Qt UI."""
    level = Signal(float)
    speech_state = Signal(bool)
    text_ready = Signal(str)
    error = Signal(str)
    toggle_enabled = Signal()
    toggle_mute = Signal()


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} v{__version__} — Settings")
        self.setMinimumWidth(360)
        self.setStyleSheet(
            "QDialog { background:#0b1220; color:#f9fafb; font-family:'Segoe UI'; }"
            "QLabel, QCheckBox { color:#e5e7eb; font-size:12px; }"
            "QComboBox, QSpinBox { background:#111827; color:#fff; border:1px solid #334155;"
            "border-radius:6px; padding:5px 8px; }"
            "QPushButton { background:#2563eb; color:#fff; border:none; border-radius:6px; padding:6px 14px; font-weight:600; }"
            "QPushButton:hover { background:#1d4ed8; }"
        )

        layout = QVBoxLayout(self)
        title = QLabel(f"<b>{APP_NAME} v{__version__}</b><br><span style='color:#93c5fd;'>Free Google Speech — No API Key Required</span>")
        layout.addWidget(title)

        form = QFormLayout()
        self.lang = QComboBox()
        self.lang.addItem("Hindi (hi-IN)", "hi-IN")
        self.lang.addItem("English India (en-IN)", "en-IN")
        self.lang.addItem("English US (en-US)", "en-US")
        idx = self.lang.findData(cfg.get("language", "hi-IN"))
        self.lang.setCurrentIndex(max(0, idx))
        form.addRow("Language:", self.lang)

        self.pos = QComboBox()
        self.pos.addItem("Top Center", "top")
        self.pos.addItem("Bottom Right Corner", "corner")
        self.pos.addItem("Custom (Dragged)", "custom")
        pidx = self.pos.findData(cfg.get("orb_position", "top"))
        self.pos.setCurrentIndex(max(0, pidx))
        form.addRow("Orb Position:", self.pos)

        self.method = QComboBox()
        self.method.addItem("Unicode SendInput (Recommended)", "unicode")
        self.method.addItem("Clipboard Paste (Ctrl+V)", "paste")
        midx = self.method.findData(cfg.get("typing_method", "unicode"))
        self.method.setCurrentIndex(max(0, midx))
        form.addRow("Typing Method:", self.method)

        self.silence = QSpinBox()
        self.silence.setRange(350, 2500)
        self.silence.setSingleStep(50)
        self.silence.setSuffix(" ms")
        self.silence.setValue(int(cfg.get("end_silence_ms", 750)))
        form.addRow("End-of-speech pause:", self.silence)
        layout.addLayout(form)

        self.cursor_only = QCheckBox("Only type when a typing cursor is active (Recommended)")
        self.cursor_only.setChecked(bool(cfg.get("cursor_only", True)))
        layout.addWidget(self.cursor_only)

        self.auto_copy = QCheckBox("Auto-copy spoken text to clipboard (Ctrl+V anywhere)")
        self.auto_copy.setChecked(bool(cfg.get("auto_copy", True)))
        layout.addWidget(self.auto_copy)

        self.auto_space = QCheckBox("Add space between spoken phrases")
        self.auto_space.setChecked(bool(cfg.get("auto_space", True)))
        layout.addWidget(self.auto_space)

        self.punct = QCheckBox('Voice punctuation ("new line", "नई लाइन", "comma", "full stop")')
        self.punct.setChecked(bool(cfg.get("voice_punctuation", True)))
        layout.addWidget(self.punct)

        self.show_text = QCheckBox('Show live "You: ..." caption under the orb')
        self.show_text.setChecked(bool(cfg.get("show_text", True)))
        layout.addWidget(self.show_text)

        hint = QLabel("<span style='color:#9ca3af;'>Shortcuts: Alt+Shift+V (On/Off) • Alt+Shift+M (Mute)</span>")
        layout.addWidget(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def patch(self) -> dict:
        return {
            "language": self.lang.currentData(),
            "orb_position": self.pos.currentData(),
            "typing_method": self.method.currentData(),
            "end_silence_ms": int(self.silence.value()),
            "cursor_only": self.cursor_only.isChecked(),
            "auto_copy": self.auto_copy.isChecked(),
            "auto_space": self.auto_space.isChecked(),
            "voice_punctuation": self.punct.isChecked(),
            "show_text": self.show_text.isChecked(),
        }


def _acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\TrishaVoiceTypingWin11")
        # ERROR_ALREADY_EXISTS = 183
        if ctypes.windll.kernel32.GetLastError() == 183:
            return False
        # Keep handle referenced for process lifetime
        globals()["_MUTEX_HANDLE"] = mutex
    except Exception:
        pass
    return True


def main() -> int:
    if not _acquire_single_instance():
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)

    icon_path = resource_path("assets/icon.ico")
    if not icon_path.exists():
        icon_path = resource_path("assets/orb.png")
    app_icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    cfg = load_config()
    cfg_lock = threading.Lock()
    last_spoken = [""]
    last_error = [""]
    speaking = [False]

    def get_cfg() -> dict:
        with cfg_lock:
            return dict(cfg)

    def update_cfg(patch: dict) -> None:
        with cfg_lock:
            cfg.update(patch)
            save_config(cfg)
        custom = (cfg["orb_x"], cfg["orb_y"]) if cfg.get("orb_x") is not None else None
        pill.apply_position(cfg.get("orb_position", "top"), custom)
        refresh_ui()

    custom_xy = (cfg["orb_x"], cfg["orb_y"]) if cfg.get("orb_x") is not None else None
    pill = TrishaPill(cfg.get("orb_position", "top"), custom_xy)
    caret = CaretMonitor()
    bridge = Bridge()

    def is_allowed() -> bool:
        c = get_cfg()
        if not c.get("enabled", True) or c.get("muted", False):
            return False
        st = caret.state()
        if st.is_password:
            return False
        if not c.get("cursor_only", True):
            return True
        return st.active

    def refresh_ui() -> None:
        c = get_cfg()
        st = caret.state()
        show_copy = bool(last_spoken[0])
        detail = f"You: {last_spoken[0]}" if (c.get("show_text", True) and last_spoken[0]) else ""
        if not c.get("enabled", True):
            pill.set_state("off", "Off", "", False)
        elif c.get("muted", False):
            pill.set_state("muted", "Muted", detail, show_copy)
        elif last_error[0]:
            pill.set_state("warning", "Mic Warning", last_error[0], show_copy)
        elif st.is_password:
            pill.set_state("idle", "Password Safe", "", False)
        elif not c.get("cursor_only", True) or st.active:
            pill.set_state("listening" if speaking[0] else "listening", "Listening…", detail, show_copy)
        else:
            pill.set_state("idle", "Ready…", detail, show_copy)

    # Wire bridge signals (always run safely on Qt main thread)
    bridge.level.connect(pill.set_level)

    def on_speech(is_talking: bool) -> None:
        speaking[0] = is_talking
        if is_talking:
            pill.set_state("listening", "Listening…", "", bool(last_spoken[0]))
        else:
            refresh_ui()

    def on_text(raw: str) -> None:
        c = get_cfg()
        if not c.get("enabled", True) or c.get("muted", False):
            return
        formatted = format_transcript(
            raw,
            auto_space=bool(c.get("auto_space", True)),
            voice_punctuation=bool(c.get("voice_punctuation", True)),
        )
        if not formatted:
            return
        last_spoken[0] = raw.strip()
        if c.get("auto_copy", True):
            copy_to_clipboard(raw.strip())
        # Re-check password box right before sending keystrokes!
        if not caret.state().is_password:
            deliver_text(formatted, method=str(c.get("typing_method", "unicode")))
        pill.set_state(
            "typing",
            "Working…",
            f"You: {last_spoken[0]}" if c.get("show_text", True) else "",
            True,
        )
        QTimer.singleShot(850, refresh_ui)

    def on_err(msg: str) -> None:
        last_error[0] = msg
        refresh_ui()

    bridge.speech_state.connect(on_speech)
    bridge.text_ready.connect(on_text)
    bridge.error.connect(on_err)
    bridge.toggle_enabled.connect(lambda: update_cfg({"enabled": not get_cfg().get("enabled", True)}))
    bridge.toggle_mute.connect(lambda: update_cfg({"muted": not get_cfg().get("muted", False)}))

    pill.toggle_mute_clicked.connect(lambda: update_cfg({"muted": not get_cfg().get("muted", False)}))
    pill.copy_clicked.connect(lambda: (copy_to_clipboard(last_spoken[0]) and pill.flash_copied()) if last_spoken[0] else None)
    pill.position_saved.connect(lambda x, y: update_cfg({"orb_position": "custom", "orb_x": x, "orb_y": y}))

    # System Tray icon & menu
    tray = QSystemTrayIcon(app_icon, app)
    tray.setToolTip(f"{APP_NAME} v{__version__} (Free Google Speech)")
    menu = QMenu()

    act_enabled = QAction("Enabled (Alt+Shift+V)", menu, checkable=True)
    act_enabled.setChecked(bool(cfg.get("enabled", True)))
    act_enabled.triggered.connect(lambda checked: update_cfg({"enabled": checked}))
    menu.addAction(act_enabled)

    act_mute = QAction("Mute Microphone (Alt+Shift+M)", menu, checkable=True)
    act_mute.setChecked(bool(cfg.get("muted", False)))
    act_mute.triggered.connect(lambda checked: update_cfg({"muted": checked}))
    menu.addAction(act_mute)

    act_cursor = QAction("Cursor-Only Mode", menu, checkable=True)
    act_cursor.setChecked(bool(cfg.get("cursor_only", True)))
    act_cursor.triggered.connect(lambda checked: update_cfg({"cursor_only": checked}))
    menu.addAction(act_cursor)

    menu.addSeparator()
    act_settings = QAction("Settings…", menu)

    def open_settings():
        dlg = SettingsDialog(get_cfg())
        if dlg.exec():
            update_cfg(dlg.patch())
            act_cursor.setChecked(bool(get_cfg().get("cursor_only", True)))

    act_settings.triggered.connect(open_settings)
    menu.addAction(act_settings)

    act_copy = QAction("Copy Last Spoken Text", menu)
    act_copy.triggered.connect(lambda: copy_to_clipboard(last_spoken[0]) if last_spoken[0] else None)
    menu.addAction(act_copy)

    menu.addSeparator()
    act_quit = QAction("Quit", menu)
    menu.addAction(act_quit)

    def sync_menu():
        c = get_cfg()
        act_enabled.setChecked(bool(c.get("enabled", True)))
        act_mute.setChecked(bool(c.get("muted", False)))
        act_cursor.setChecked(bool(c.get("cursor_only", True)))

    menu.aboutToShow.connect(sync_menu)
    tray.setContextMenu(menu)
    tray.show()

    speech = FreeSpeechEngine(
        get_config=get_cfg,
        is_allowed_to_type=is_allowed,
        on_level=bridge.level.emit,
        on_speech_state=bridge.speech_state.emit,
        on_text=bridge.text_ready.emit,
        on_error=bridge.error.emit,
    )
    hotkeys = GlobalHotkeys(
        on_toggle_enabled=bridge.toggle_enabled.emit,
        on_toggle_mute=bridge.toggle_mute.emit,
    )

    def shutdown():
        speech.stop()
        hotkeys.stop()
        caret.stop()
        tray.hide()
        app.quit()

    act_quit.triggered.connect(shutdown)

    # Periodic UI refresh so pill flips instantly between Ready… and Listening… when cursor moves
    ui_timer = QTimer(interval=300, timeout=refresh_ui)
    ui_timer.start()

    caret.start()
    speech.start()
    hotkeys.start()
    refresh_ui()
    pill.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
