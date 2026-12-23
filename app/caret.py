"""Windows 11 typing-cursor (caret) detection with password-field safety block.

Uses a fast two-tier strategy:
  1. Win32 GetGUIThreadInfo() — instant check for real blinking caret (Notepad, Word, Win32 apps)
     and checks ES_PASSWORD window style to strictly refuse password boxes.
  2. Optional Windows UI Automation (via `uiautomation` package if available) — detects Edit /
     Document / ComboBox controls inside modern apps (WhatsApp Desktop, Chrome, Edge, VS Code,
     Antigravity, Electron apps) AND blocks IsPassword fields.
"""
from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"
ES_PASSWORD = 0x0020
GWL_STYLE = -16
GUI_CARETBLINKING = 0x00000001


@dataclass
class CaretState:
    active: bool
    is_password: bool = False
    source: str = "none"


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND),
            ("hwndFocus", wintypes.HWND),
            ("hwndCapture", wintypes.HWND),
            ("hwndMenuOwner", wintypes.HWND),
            ("hwndMoveSize", wintypes.HWND),
            ("hwndCaret", wintypes.HWND),
            ("rcCaret", RECT),
        ]

    class CURSORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hCursor", wintypes.HANDLE),
            ("ptScreenPos", wintypes.POINT),
        ]

    IDC_IBEAM = 32513
    _ibeam_handle = user32.LoadCursorW(None, IDC_IBEAM)
    _win32_lock = threading.Lock()


def _check_win32_caret() -> CaretState:
    if not IS_WINDOWS:
        return CaretState(active=True, is_password=False, source="dev")

    fg = user32.GetForegroundWindow()
    if not fg:
        return CaretState(active=False)

    tid = user32.GetWindowThreadProcessId(fg, None)
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    ok = user32.GetGUIThreadInfo(tid, ctypes.byref(info))
    if not ok:
        return CaretState(active=False)

    # Check if focused control is a Win32 password box
    if info.hwndFocus:
        style = user32.GetWindowLongW(info.hwndFocus, GWL_STYLE)
        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(info.hwndFocus, cls_buf, 64)
        cls_name = (cls_buf.value or "").lower()
        if "edit" in cls_name and (style & ES_PASSWORD):
            return CaretState(active=False, is_password=True, source="win32-password")

    # Classic blinking caret (Notepad, WordPad, Win32 Edit/RichEdit, etc.)
    if info.hwndCaret and (info.rcCaret.right > info.rcCaret.left or info.rcCaret.bottom > info.rcCaret.top):
        return CaretState(active=True, is_password=False, source="win32-caret")
    if info.flags & GUI_CARETBLINKING:
        return CaretState(active=True, is_password=False, source="win32-blink")

    return CaretState(active=False, is_password=False, source="win32-none")


def _check_uia_focus() -> CaretState | None:
    """Detect editable focus in modern Chromium/Electron/Office apps via UI Automation."""
    if not IS_WINDOWS:
        return None
    try:
        import uiautomation as auto  # type: ignore

        ctrl = auto.GetFocusedControl()
        if not ctrl:
            return None
        try:
            if ctrl.IsPassword:
                return CaretState(active=False, is_password=True, source="uia-password")
        except Exception:
            pass

        ctype = (ctrl.ControlTypeName or "").lower()
        # EditControl, DocumentControl (Word, Notion, Chrome editors), ComboBoxControl
        if ctype in ("editcontrol", "documentcontrol", "comboboxcontrol"):
            # Skip read-only controls when UIA explicitly says IsReadOnly == True
            try:
                vp = ctrl.GetValuePattern()
                if vp and getattr(vp, "IsReadOnly", False):
                    return CaretState(active=False, is_password=False, source="uia-readonly")
            except Exception:
                pass
            return CaretState(active=True, is_password=False, source=f"uia-{ctype}")

        # Fallback: check if TextPattern reports a visible caret / editable selection
        try:
            tp = ctrl.GetTextPattern()
            if tp and "text" in (ctrl.ClassName or "").lower():
                return CaretState(active=True, is_password=False, source="uia-textpattern")
        except Exception:
            pass
        return CaretState(active=False, is_password=False, source=f"uia-{ctype}")
    except Exception:
        return None


def _check_ibeam_cursor() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        ci = CURSORINFO()
        ci.cbSize = ctypes.sizeof(CURSORINFO)
        if user32.GetCursorInfo(ctypes.byref(ci)) and ci.flags == 1:
            return ci.hCursor == _ibeam_handle
    except Exception:
        pass
    return False


class CaretMonitor:
    """Background daemon polling active typing cursor without burning CPU."""

    def __init__(self, poll_sec: float = 0.25):
        self.poll_sec = poll_sec
        self._state = CaretState(active=False)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_uia = 0.0
        self._uia_cache: CaretState | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="TrishaCaretMonitor")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def state(self) -> CaretState:
        with self._lock:
            return self._state

    def _run(self) -> None:
        # Initialize COM on this background thread for UI Automation
        com_inited = False
        if IS_WINDOWS:
            try:
                import comtypes  # type: ignore
                comtypes.CoInitialize()
                com_inited = True
            except Exception:
                pass
        try:
            while not self._stop.is_set():
                st = _check_win32_caret()
                now = time.monotonic()
                if not st.is_password and (not st.active):
                    # Poll UI Automation every ~0.45s for Chrome/Edge/WhatsApp/VS Code/Word
                    if now - self._last_uia >= 0.45:
                        self._last_uia = now
                        self._uia_cache = _check_uia_focus()
                    if self._uia_cache is not None:
                        st = self._uia_cache
                with self._lock:
                    self._state = st
                time.sleep(self.poll_sec)
        finally:
            if com_inited:
                try:
                    import comtypes  # type: ignore
                    comtypes.CoUninitialize()
                except Exception:
                    pass
