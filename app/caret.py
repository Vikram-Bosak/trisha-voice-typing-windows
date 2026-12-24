"""Windows 11 typing-cursor (caret) detection with password-field safety block.

Upgraded for Windows 11 modern apps (WinUI 3 Notepad, WebView2 WhatsApp Desktop,
MS Word, Chrome, Edge, VS Code, Antigravity):
  1. Win32 GetGUIThreadInfo() — instant caret detection & ES_PASSWORD safety check.
  2. Windows UI Automation — checks ControlTypeName, IsPassword, ValuePattern.IsReadOnly,
     AND TextPattern / TextEditPattern.
  3. Clean 0.18s poll so the orb flips to Listening… instantly on click.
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
        # Can't inspect Win32 caret; let UIA decide, else allow (better than blocking typing).
        return CaretState(active=False, is_password=False, source="win32-unknown")

    if info.hwndFocus:
        style = user32.GetWindowLongW(info.hwndFocus, GWL_STYLE)
        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(info.hwndFocus, cls_buf, 64)
        cls_name = (cls_buf.value or "").lower()
        if "edit" in cls_name and (style & ES_PASSWORD):
            return CaretState(active=False, is_password=True, source="win32-password")

    if info.hwndCaret and (info.rcCaret.right > info.rcCaret.left or info.rcCaret.bottom > info.rcCaret.top):
        return CaretState(active=True, is_password=False, source="win32-caret")
    if info.flags & GUI_CARETBLINKING:
        return CaretState(active=True, is_password=False, source="win32-blink")

    # No Win32 caret signal. Return inactive so monitor can consult UIA; monitor will
    # apply a safe fallback if UIA is unavailable.
    return CaretState(active=False, is_password=False, source="win32-none")


def _check_uia_focus() -> CaretState | None:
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
        cname = (ctrl.ClassName or "").lower()
        # Support Edit, Document (Word, WinUI 3 Notepad, Chrome, WhatsApp), ComboBox, RichEdit
        if ctype in ("editcontrol", "documentcontrol", "comboboxcontrol") or "richedit" in cname or "textbox" in cname:
            try:
                vp = ctrl.GetValuePattern()
                if vp and getattr(vp, "IsReadOnly", False):
                    return CaretState(active=False, is_password=False, source="uia-readonly")
            except Exception:
                pass
            return CaretState(active=True, is_password=False, source=f"uia-{ctype}")

        # TextEdit / TextPattern check (custom Electron / React editors)
        try:
            if ctrl.IsKeyboardFocusable:
                tp = ctrl.GetTextEditPattern()
                if tp:
                    return CaretState(active=True, is_password=False, source="uia-textedit")
        except Exception:
            pass
        try:
            tp2 = ctrl.GetTextPattern()
            if tp2 and ("text" in cname or "input" in cname or "editor" in cname or "contenteditable" in cname):
                return CaretState(active=True, is_password=False, source="uia-text")
        except Exception:
            pass

        return CaretState(active=False, is_password=False, source=f"uia-{ctype}")
    except Exception:
        return None


class CaretMonitor:
    """Fast background daemon polling active typing cursor."""

    def __init__(self, poll_sec: float = 0.18):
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
                if not st.is_password and not st.active:
                    if now - self._last_uia >= 0.30:
                        self._last_uia = now
                        self._uia_cache = _check_uia_focus()
                    if self._uia_cache is not None:
                        st = self._uia_cache
                    else:
                        # If caret/UIA can't be detected (some modern apps), do not block typing.
                        # Keep a safe fallback active when a foreground window exists.
                        if user32.GetForegroundWindow():
                            st = CaretState(active=True, is_password=False, source="fallback-foreground")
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
