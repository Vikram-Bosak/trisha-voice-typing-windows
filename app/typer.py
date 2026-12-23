"""Unicode typing for Windows 11 via SendInput (KEYEVENTF_UNICODE) + safe clipboard copy.

Properly encodes Hindi Devanagari, Hinglish, English, punctuation, newlines, and emojis
(UTF-16 surrogate pairs) into ANY Windows 11 application without switching keyboard layouts!
"""
from __future__ import annotations

import re
import sys
import time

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
        # Tidy spacing around punctuation
        clean = re.sub(r"\s+([,.?!:])", r"\1", clean)
        clean = re.sub(r"\s*\n\s*", "\n", clean)
    if auto_space and not clean.endswith(("\n", " ")):
        clean += " "
    return clean


def copy_to_clipboard(text: str) -> bool:
    try:
        import pyperclip  # type: ignore
        pyperclip.copy(text)
        return True
    except Exception:
        return False


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    VK_RETURN = 0x0D
    VK_CONTROL = 0x11
    VK_V = 0x56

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
        """Send arbitrary Unicode text (Hindi/English/emojis) cleanly via Win32 SendInput."""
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
            # Flush in modest chunks so Windows apps never drop characters
            if len(batch) >= 80:
                _send_inputs(batch)
                batch.clear()
                time.sleep(0.008)
        if batch:
            _send_inputs(batch)

    def paste_text(text: str) -> None:
        """Alternative method: copy to clipboard and send Ctrl+V."""
        if not copy_to_clipboard(text):
            type_unicode(text)
            return
        time.sleep(0.03)
        _send_inputs([
            _key_event(VK_CONTROL, 0, 0),
            _key_event(VK_V, 0, 0),
            _key_event(VK_V, 0, KEYEVENTF_KEYUP),
            _key_event(VK_CONTROL, 0, KEYEVENTF_KEYUP),
        ])
else:
    def type_unicode(text: str) -> None:  # pragma: no cover
        print("[DEV TYPE]", repr(text))

    def paste_text(text: str) -> None:  # pragma: no cover
        print("[DEV PASTE]", repr(text))


def deliver_text(text: str, method: str = "unicode") -> None:
    if not text:
        return
    if method == "paste":
        paste_text(text)
    else:
        type_unicode(text)
