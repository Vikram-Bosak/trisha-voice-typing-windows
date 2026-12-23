"""Fast Unicode typing for Windows 11 + native Win32 clipboard + desktop shortcut/startup helpers.

Uses instant CF_UNICODETEXT + Ctrl+V paste by default so Hindi Devanagari matras,
Hinglish, English, and emojis appear in <15ms across Word, Notepad (WinUI 3),
WhatsApp Desktop, VS Code, Chrome, Edge, and Antigravity without dropped letters.
Also supports SendInput KEYEVENTF_UNICODE mode.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

PUNCTUATION_RULES: list[tuple[str, str]] = [
    (r"\b(new line|next line|नई लाइन|नया लाइन|अगली लाइन)\b", "\n"),
    (r"\b(full stop|period|पूर्ण विराम|फुल स्टॉप)\b", "."),
    (r"\b(comma|कोमा|अल्प विराम)\b", ","),
    (r"\b(question mark|प्रश्न चिन्ह|क्वेश्चन मार्क)\b", "?"),
    (r"\b(exclamation mark|exclamation|विस्मयादिबोधक)\b", "!"),
    (r"\b(colon|कोलन)\b", ":"),
]


def format_transcript(text: str, auto_space: bool = True, voice_punctuation: bool = True) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    if voice_punctuation:
        for pat, rep in PUNCTUATION_RULES:
            clean = re.sub(pat, rep, clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s+([,.?!:])", r"\1", clean)
        clean = re.sub(r"\s*\n\s*", "\n", clean)
    if auto_space and not clean.endswith(("\n", " ")):
        clean += " "
    return clean


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    VK_RETURN = 0x0D
    VK_CONTROL = 0x11
    VK_V = 0x56
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("ki", KEYBDINPUT),
            ("mi", MOUSEINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("u", _INPUT_UNION),
        ]

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    def copy_to_clipboard(text: str) -> bool:
        """Reliable native Win32 UTF-16 clipboard setter with pyperclip fallback."""
        data = (text + "\0").encode("utf-16-le")
        for _ in range(4):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                    if hmem:
                        ptr = kernel32.GlobalLock(hmem)
                        if ptr:
                            ctypes.memmove(ptr, data, len(data))
                            kernel32.GlobalUnlock(hmem)
                            user32.SetClipboardData(CF_UNICODETEXT, hmem)
                            return True
                finally:
                    user32.CloseClipboard()
            time.sleep(0.015)
        try:
            import pyperclip  # type: ignore
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def _send_inputs(items: list[INPUT]) -> None:
        if not items:
            return
        arr = (INPUT * len(items))(*items)
        user32.SendInput(len(items), ctypes.byref(arr), ctypes.sizeof(INPUT))

    def _key_event(vk: int, scan: int = 0, flags: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki.wVk = vk
        inp.u.ki.wScan = scan
        inp.u.ki.dwFlags = flags
        inp.u.ki.time = 0
        inp.u.ki.dwExtraInfo = 0
        return inp

    def type_unicode(text: str) -> None:
        """Send Unicode characters via Win32 SendInput."""
        batch: list[INPUT] = []
        for ch in text:
            if ch == "\r":
                continue
            if ch == "\n":
                batch.append(_key_event(VK_RETURN, 0, 0))
                batch.append(_key_event(VK_RETURN, 0, KEYEVENTF_KEYUP))
                continue
            raw = ch.encode("utf-16-le")
            for i in range(0, len(raw), 2):
                code_unit = int.from_bytes(raw[i : i + 2], "little")
                batch.append(_key_event(0, code_unit, KEYEVENTF_UNICODE))
                batch.append(_key_event(0, code_unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            if len(batch) >= 60:
                _send_inputs(batch)
                batch.clear()
                time.sleep(0.005)
        if batch:
            _send_inputs(batch)

    def paste_text(text: str) -> None:
        """Instantaneous typing for Hindi/English/emojis via native clipboard + Ctrl+V."""
        if not copy_to_clipboard(text):
            type_unicode(text)
            return
        time.sleep(0.015)
        _send_inputs([
            _key_event(VK_CONTROL, 0, 0),
            _key_event(VK_V, 0, 0),
            _key_event(VK_V, 0, KEYEVENTF_KEYUP),
            _key_event(VK_CONTROL, 0, KEYEVENTF_KEYUP),
        ])

    def create_desktop_shortcut() -> tuple[bool, str]:
        """Create a real 'Trisha Voice Typing' shortcut icon on the Windows Desktop."""
        try:
            exe = sys.executable if getattr(sys, "frozen", False) else sys.executable
            workdir = str(Path(exe).resolve().parent)
            args = "" if getattr(sys, "frozen", False) else f'"{Path(__file__).resolve().parent.parent / "run_trisha.py"}"'
            desktop = Path(os.path.expanduser("~")) / "Desktop"
            lnk = desktop / "Trisha Voice Typing.lnk"
            ps_script = (
                f'$ws = New-Object -ComObject WScript.Shell; '
                f'$s = $ws.CreateShortcut("{lnk}"); '
                f'$s.TargetPath = "{exe}"; '
                f'$s.Arguments = \'{args}\'; '
                f'$s.WorkingDirectory = "{workdir}"; '
                f'$s.IconLocation = "{exe},0"; '
                f'$s.Description = "Trisha Voice Typing — Free Google Speech"; '
                f'$s.Save()'
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                capture_output=True, text=True, timeout=10,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            if res.returncode == 0 and lnk.exists():
                return True, f"Desktop icon created: {lnk.name}"
            return False, (res.stderr or "Could not create shortcut").strip()[:100]
        except Exception as e:
            return False, str(e)[:100]

    def set_startup_enabled(enable: bool) -> bool:
        """Toggle Windows auto-start via HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""
        try:
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as k:
                if enable:
                    exe = sys.executable
                    cmd = f'"{exe}"' if getattr(sys, "frozen", False) else f'"{exe}" "{Path(__file__).resolve().parent.parent / "run_trisha.py"}"'
                    winreg.SetValueEx(k, "TrishaVoiceTyping", 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(k, "TrishaVoiceTyping")
                    except FileNotFoundError:
                        pass
            return True
        except Exception:
            return False
else:
    def copy_to_clipboard(text: str) -> bool:  # pragma: no cover
        try:
            import pyperclip  # type: ignore
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def type_unicode(text: str) -> None:  # pragma: no cover
        print("[DEV TYPE]", repr(text))

    def paste_text(text: str) -> None:  # pragma: no cover
        print("[DEV PASTE]", repr(text))

    def create_desktop_shortcut() -> tuple[bool, str]:  # pragma: no cover
        return False, "Windows only"

    def set_startup_enabled(enable: bool) -> bool:  # pragma: no cover
        return False


def deliver_text(text: str, method: str = "paste") -> None:
    if not text:
        return
    if method == "unicode":
        type_unicode(text)
    else:
        paste_text(text)
