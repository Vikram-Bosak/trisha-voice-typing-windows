"""Trisha Voice Typing v1.1.0 for Windows 11 — System Tray + Always-On Pill Entrypoint.

Free Google Speech (NO API KEY needed!), fast auto-VAD streaming chunks, instant Unicode Ctrl+V
typing across ALL Windows 11 apps, desktop shortcut helper, right-click menu right on the pill,
live mic meter inside Settings, auto-clipboard copy, and global hotkeys (Alt+Shift+V / Alt+Shift+M).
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
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
)

from . import APP_NAME, __version__
from .caret import CaretMonitor
from .config import load_config, resource_path, save_config
from .hotkeys import GlobalHotkeys
from .overlay import TrishaPill
from .speech import FreeSpeechEngine, list_input_devices
from .typer import (
    copy_to_clipboard,
    create_desktop_shortcut,
    deliver_text,
    format_transcript,
    set_startup_enabled,
)


class Bridge(QObject):
    level = Signal(float)
    speech_state = Signal(bool)
    transcribing = Signal(bool)
    text_ready = Signal(str)
    error = Signal(str)
    toggle_enabled = Signal()
    toggle_mute = Signal()


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, bridge: Bridge, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} v{__version__} — Settings")
        self.setMinimumWidth(410)
        self.setStyleSheet(
            "QDialog { background:#0b1220; color:#f9fafb; font-family:'Segoe UI'; }"
            "QLabel, QCheckBox { color:#e5e7eb; font-size:12px; }"
            "QComboBox, QSpinBox { background:#111827; color:#fff; border:1px solid #334155;"
            "border-radius:6px; padding:5px 8px; }"
            "QPushButton { background:#2563eb; color:#fff; border:none; border-radius:6px; padding:6px 12px; font-weight:600; }"
            "QPushButton:hover { background:#1d4ed8; }"
            "QProgressBar { background:#1e293b; border:1px solid #334155; border-radius:5px; height:10px; }"
            "QProgressBar::chunk { background:#10b981; border-radius:4px; }"
        )

        layout = QVBoxLayout(self)
        title = QLabel(
            f"<b>{APP_NAME} v{__version__}</b><br>"
            "<span style='color:#93c5fd;'>Free Google Speech — No API Key Required</span>"
        )
        layout.addWidget(title)

        form = QFormLayout()

        self.mic = QComboBox()
        for dev_id, name in list_input_devices():
            self.mic.addItem(name[:46], dev_id)
        cur_dev = cfg.get("mic_device", None)
        didx = self.mic.findData(cur_dev)
        self.mic.setCurrentIndex(max(0, didx))
        form.addRow("Microphone:", self.mic)

        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        form.addRow("Live Mic Level:", self.meter)
        self._bridge = bridge
        self._bridge.level.connect(self._on_level)

        self.lang = QComboBox()
        self.lang.addItem("Hindi (hi-IN)", "hi-IN")
        self.lang.addItem("English India (en-IN)", "en-IN")
        self.lang.addItem("English US (en-US)", "en-US")
        self.lang.setCurrentIndex(max(0, self.lang.findData(cfg.get("language", "hi-IN"))))
        form.addRow("Language:", self.lang)

        self.pos = QComboBox()
        self.pos.addItem("Top Center", "top")
        self.pos.addItem("Bottom Right Corner", "corner")
        self.pos.addItem("Custom (Dragged)", "custom")
        self.pos.setCurrentIndex(max(0, self.pos.findData(cfg.get("orb_position", "top"))))
        form.addRow("Orb Position:", self.pos)

        self.method = QComboBox()
        self.method.addItem("Instant Paste Ctrl+V (Fastest for Hindi)", "paste")
        self.method.addItem("Unicode SendInput (No Clipboard Touch)", "unicode")
        self.method.setCurrentIndex(max(0, self.method.findData(cfg.get("typing_method", "paste"))))
        form.addRow("Typing Method:", self.method)

        self.silence = QSpinBox()
        self.silence.setRange(280, 2000)
        self.silence.setSingleStep(50)
        self.silence.setSuffix(" ms")
        self.silence.setValue(int(cfg.get("end_silence_ms", 450)))
        form.addRow("Pause before typing:", self.silence)
        layout.addLayout(form)

        self.cursor_only = QCheckBox("Only type when a typing cursor is active")
        self.cursor_only.setChecked(bool(cfg.get("cursor_only", True)))
        layout.addWidget(self.cursor_only)

        self.auto_vad = QCheckBox("Auto-adjust mic sensitivity (best for quiet laptop mics)")
        self.auto_vad.setChecked(bool(cfg.get("auto_vad", True)))
        layout.addWidget(self.auto_vad)

        self.auto_copy = QCheckBox("Auto-copy spoken text to clipboard")
        self.auto_copy.setChecked(bool(cfg.get("auto_copy", True)))
        layout.addWidget(self.auto_copy)

        self.auto_space = QCheckBox("Add space between spoken phrases")
        self.auto_space.setChecked(bool(cfg.get("auto_space", True)))
        layout.addWidget(self.auto_space)

        self.punct = QCheckBox('Voice punctuation ("new line", "नई लाइन", "comma", "full stop")')
        self.punct.setChecked(bool(cfg.get("voice_punctuation", True)))
        layout.addWidget(self.punct)

        self.show_text = QCheckBox('Show live caption (off = minimal UI)')
        self.show_text.setChecked(bool(cfg.get("show_text", True)))
        layout.addWidget(self.show_text)

        self.startup = QCheckBox("Start Trisha automatically with Windows 11")
        self.startup.setChecked(bool(cfg.get("start_with_windows", False)))
        layout.addWidget(self.startup)

        sc_row = QHBoxLayout()
        sc_btn = QPushButton("Create Desktop Shortcut Icon")
        sc_btn.setStyleSheet("background:#4f46e5;")
        sc_lbl = QLabel("")
        sc_lbl.setStyleSheet("color:#6ee7b7;font-size:11px;")

        def make_icon():
            ok, msg = create_desktop_shortcut()
            sc_lbl.setText("✓ " + msg if ok else msg)
            sc_lbl.setStyleSheet(f"color:{'#6ee7b7' if ok else '#fca5a5'};font-size:11px;")

        sc_btn.clicked.connect(make_icon)
        sc_row.addWidget(sc_btn)
        sc_row.addWidget(sc_lbl, 1)
        layout.addLayout(sc_row)

        hint = QLabel("<span style='color:#9ca3af;'>Tip: Right-click the glowing orb pill anytime for quick Settings / Mute / Quit.</span>")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_level(self, val: float) -> None:
        self.meter.setValue(int(max(0.0, min(1.0, val)) * 100))

    def closeEvent(self, ev):
        try:
            self._bridge.level.disconnect(self._on_level)
        except Exception:
            pass
        super().closeEvent(ev)

    def accept(self):
        try:
            self._bridge.level.disconnect(self._on_level)
        except Exception:
            pass
        super().accept()

    def reject(self):
        try:
            self._bridge.level.disconnect(self._on_level)
        except Exception:
            pass
        super().reject()

    def patch(self) -> dict:
        return {
            "mic_device": self.mic.currentData(),
            "language": self.lang.currentData(),
            "orb_position": self.pos.currentData(),
            "typing_method": self.method.currentData(),
            "end_silence_ms": int(self.silence.value()),
            "cursor_only": self.cursor_only.isChecked(),
            "auto_vad": self.auto_vad.isChecked(),
            "auto_copy": self.auto_copy.isChecked(),
            "auto_space": self.auto_space.isChecked(),
            "voice_punctuation": self.punct.isChecked(),
            "show_text": self.show_text.isChecked(),
            "start_with_windows": self.startup.isChecked(),
        }


def _acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\TrishaVoiceTypingWin11")
        if ctypes.windll.kernel32.GetLastError() == 183:
            return False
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
    transcribing = [False]

    def get_cfg() -> dict:
        with cfg_lock:
            return dict(cfg)

    def update_cfg(patch: dict) -> None:
        with cfg_lock:
            cfg.update(patch)
            save_config(cfg)
        if "start_with_windows" in patch:
            set_startup_enabled(bool(patch["start_with_windows"]))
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
        # Minimal UI: only "टाइपिंग" + animation.
        # Red animation when cursor is active / listening / speaking (like before).
        if not c.get("enabled", True):
            pill.set_state("idle", "टाइपिंग", "", False)
        elif c.get("muted", False):
            pill.set_state("muted", "टाइपिंग", "", False)
        elif last_error[0]:
            pill.set_state("warning", "टाइपिंग", "", False)
        elif st.is_password:
            pill.set_state("idle", "टाइपिंग", "", False)
        elif transcribing[0] or speaking[0]:
            # Use listening(red) style so animation stays red while capturing/typing.
            pill.set_state("listening", "टाइपिंग", "", False)
        elif not c.get("cursor_only", True) or st.active:
            pill.set_state("listening", "टाइपिंग", "", False)
        else:
            # Cursor not active yet: keep gentle animation, turns red when cursor is active.
            pill.set_state("idle", "टाइपिंग", "", False)

    bridge.level.connect(pill.set_level)

    def on_speech(is_talking: bool) -> None:
        speaking[0] = is_talking
        refresh_ui()

    def on_transcribing(active: bool) -> None:
        transcribing[0] = active
        refresh_ui()

    def on_text(raw: str) -> None:
        c = get_cfg()
        if not c.get(enabled, True) or c.get(muted, False):
            return
        formatted = format_transcript(
            raw,
            auto_space=bool(c.get(auto_space, True)),
            voice_punctuation=bool(c.get(voice_punctuation, True)),
        )
        if not formatted:
            return
        last_spoken[0] = raw.strip()
        # Type immediately (real-time feel) into active field.
        if not caret.state().is_password:
            deliver_text(formatted, method=str(c.get(typing_method, paste)))
        # Keep clipboard copy (silent) as requested.
        if c.get(auto_copy, True):
            copy_to_clipboard(raw.strip())
        # Keep UI minimal: only टाइपिंग + animation.
        refresh_ui()

    def on_err(msg: str) -> None:
        last_error[0] = msg
        refresh_ui()

    bridge.speech_state.connect(on_speech)
    bridge.transcribing.connect(on_transcribing)
    bridge.text_ready.connect(on_text)
    bridge.error.connect(on_err)
    bridge.toggle_enabled.connect(lambda: update_cfg({"enabled": not get_cfg().get("enabled", True)}))
    bridge.toggle_mute.connect(lambda: update_cfg({"muted": not get_cfg().get("muted", False)}))

    pill.toggle_mute_clicked.connect(lambda: update_cfg({"muted": not get_cfg().get("muted", False)}))
    pill.copy_clicked.connect(lambda: (copy_to_clipboard(last_spoken[0]) and pill.flash_copied()) if last_spoken[0] else None)
    pill.position_saved.connect(lambda x, y: update_cfg({"orb_position": "custom", "orb_x": x, "orb_y": y}))

    menu = QMenu()

    act_enabled = QAction("Enabled (Alt+Shift+V)", menu, checkable=True)
    act_enabled.triggered.connect(lambda checked: update_cfg({"enabled": checked}))
    menu.addAction(act_enabled)

    act_mute = QAction("Mute Microphone (Alt+Shift+M)", menu, checkable=True)
    act_mute.triggered.connect(lambda checked: update_cfg({"muted": checked}))
    menu.addAction(act_mute)

    act_cursor = QAction("Cursor-Only Mode (uncheck to Always Type)", menu, checkable=True)
    act_cursor.triggered.connect(lambda checked: update_cfg({"cursor_only": checked}))
    menu.addAction(act_cursor)

    menu.addSeparator()
    act_settings = QAction("Settings & Mic Setup…", menu)

    def open_settings():
        dlg = SettingsDialog(get_cfg(), bridge)
        if dlg.exec():
            update_cfg(dlg.patch())

    act_settings.triggered.connect(open_settings)
    menu.addAction(act_settings)

    act_shortcut = QAction("Create Desktop Shortcut Icon", menu)
    act_shortcut.triggered.connect(lambda: create_desktop_shortcut())
    menu.addAction(act_shortcut)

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
    # Right-click directly on the orb pill opens the exact same menu!
    pill.context_menu_requested.connect(lambda pos: (sync_menu(), menu.exec(pos)))

    tray = QSystemTrayIcon(app_icon, app)
    tray.setToolTip(f"{APP_NAME} v{__version__} (Free Google Speech)")
    tray.setContextMenu(menu)
    tray.show()

    speech = FreeSpeechEngine(
        get_config=get_cfg,
        is_allowed_to_type=is_allowed,
        on_level=bridge.level.emit,
        on_speech_state=bridge.speech_state.emit,
        on_transcribing=bridge.transcribing.emit,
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

    ui_timer = QTimer(interval=220, timeout=refresh_ui)
    ui_timer.start()

    caret.start()
    speech.start()
    hotkeys.start()
    refresh_ui()
    pill.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
