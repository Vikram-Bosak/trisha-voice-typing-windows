"""Global Windows hotkeys via Win32 RegisterHotKey (no elevated admin rights required!).

  Alt+Shift+V -> Toggle Extension On / Off
  Alt+Shift+M -> Mute / Unmute Microphone
"""
from __future__ import annotations

import sys
import threading
from typing import Callable

IS_WINDOWS = sys.platform == "win32"


class GlobalHotkeys:
    def __init__(self, on_toggle_enabled: Callable[[], None], on_toggle_mute: Callable[[], None]):
        self.on_toggle_enabled = on_toggle_enabled
        self.on_toggle_mute = on_toggle_mute
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tid: int = 0

    def start(self) -> None:
        if not IS_WINDOWS:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="TrishaHotkeys")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if IS_WINDOWS and self._tid:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()

        MOD_ALT = 0x0001
        MOD_SHIFT = 0x0004
        MOD_NOREPEAT = 0x4000
        WM_HOTKEY = 0x0312
        VK_V = 0x56
        VK_M = 0x4D

        ID_ENABLED = 101
        ID_MUTE = 102

        user32.RegisterHotKey(None, ID_ENABLED, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_V)
        user32.RegisterHotKey(None, ID_MUTE, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_M)
        try:
            msg = wintypes.MSG()
            while not self._stop.is_set() and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == WM_HOTKEY:
                    if msg.wParam == ID_ENABLED:
                        self.on_toggle_enabled()
                    elif msg.wParam == ID_MUTE:
                        self.on_toggle_mute()
        finally:
            user32.UnregisterHotKey(None, ID_ENABLED)
            user32.UnregisterHotKey(None, ID_MUTE)
