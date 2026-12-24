"""Persistent JSON configuration stored in %APPDATA%/TrishaVoiceTyping/config.json."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "muted": False,
    "language": "hi-IN",        # hi-IN | en-IN | en-US
    "cursor_only": True,        # Only type when a typing cursor / input box is active
    "auto_copy": True,          # Auto-copy spoken text to clipboard
    "auto_space": True,         # Insert trailing space between phrases
    "voice_punctuation": True,  # "new line", "नई लाइन", "comma", "full stop", etc.
    "show_text": False,         # Keep UI minimal (no live transcript caption)
    "orb_position": "top",      # top | corner | custom
    "orb_x": None,
    "orb_y": None,
    "mic_device": None,         # None = default mic, or integer sounddevice index
    "auto_vad": True,           # Auto-calibrate noise floor for quiet laptop mics
    "vad_threshold": 0.009,     # Base RMS threshold (0..1) when auto_vad is off
    "end_silence_ms": 320,      # Fast 320ms silence flush for real-time feel
    "flush_chunk_sec": 1.2,     # Flush speech chunks quickly for real-time typing
    "max_phrase_sec": 10,       # Safety cap before flushing
    "typing_method": "paste",   # paste (instant Unicode Ctrl+V) | unicode (SendInput)
    "start_with_windows": False,
}


def config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    p = Path(base) / "TrishaVoiceTyping"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return config_dir() / "config.json"


def resource_path(relative: str) -> Path:
    """Resolve asset paths cleanly both from source and inside PyInstaller --onefile."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent.parent / relative


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    p = config_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in DEFAULTS:
                        cfg[k] = v
        except Exception:
            pass
    # Migrate old slow defaults to real-time defaults (keeps app feeling live after update)
    try:
        if int(cfg.get("end_silence_ms", 320)) >= 450:
            cfg["end_silence_ms"] = DEFAULTS["end_silence_ms"]
        if float(cfg.get("flush_chunk_sec", 1.2)) >= 2.0:
            cfg["flush_chunk_sec"] = DEFAULTS["flush_chunk_sec"]
        if int(cfg.get("max_phrase_sec", 10)) >= 12:
            cfg["max_phrase_sec"] = DEFAULTS["max_phrase_sec"]
        # Default to minimal UI (user can re-enable caption in settings)
        if cfg.get("show_text") is True and not p.exists():
            pass
    except Exception:
        pass
    # For minimal real-time UI, keep caption off unless user explicitly turns it on later.
    # (Existing users who never touched it will get the new default on fresh config only.)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    try:
        clean = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
        config_path().write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
