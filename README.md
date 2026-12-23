# Trisha Voice Typing — Windows 11 (`v1.0.0`)

Always-on **pure Voice Typing** desktop app for **Windows 11** using **Free Google Speech Recognition (no API key needed)**.

## Features
- **Works in ANY Windows 11 app:** Notepad, MS Word, Excel, WhatsApp Desktop, Telegram, VS Code, Chrome, Edge, Antigravity, etc. via Win32 Unicode `SendInput` (`KEYEVENTF_UNICODE`).
- **Free Google Speech (No API Key):** `hi-IN` (Hindi), `en-IN`, `en-US` with energy VAD + 360ms pre-roll + RMS equalizer.
- **Same Trisha Orb Pill:** Always-on-top dark navy pill with glowing orb + 28 crisp white radial bars + Copy button + Mute/Stop button (`WS_EX_NOACTIVATE` — never steals focus!).
- **Cursor-Only Detection & Password Safety:** Detects Win32 blinking carets + modern Chromium/Electron/Office editable controls via UI Automation, and strictly skips password fields.
- **Auto-Copy Clipboard + Global Hotkeys:** `Alt+Shift+V` (On/Off), `Alt+Shift+M` (Mute/Unmute), and System Tray settings.

## Download `.exe`
Grab **`TrishaVoiceTyping-Windows11-v1.0.0.exe`** from [GitHub Releases](https://github.com/Vikram-Bosak/trisha-voice-typing-windows/releases/latest) (built automatically via GitHub Actions on `windows-latest`).

## Run from source (Windows 11)
```powershell
pip install -r requirements.txt
python run_trisha.py
```
