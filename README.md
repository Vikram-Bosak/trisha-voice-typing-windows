# Trisha Voice Typing — Windows 11 (`v1.1.0`)

Fast, always-on **pure Voice Typing** desktop app for **Windows 11** using **Free Google Speech (no API key needed)**.

## Download
- **Recommended Installer (creates Desktop & Start Menu icons + Uninstaller):**
  **`TrishaVoiceTyping-Setup-v1.1.0.exe`** on [GitHub Releases](https://github.com/Vikram-Bosak/trisha-voice-typing-windows/releases/latest)
- **Portable (no install):** `TrishaVoiceTyping-Portable-v1.1.0.exe`
- **Landing page:** https://vikram-bosak.github.io/trisha-voice-typing-windows/

## What's New in `v1.1.0`
- **Real Inno Setup Windows Installer (`Setup.exe`):** Automatically creates Desktop shortcut icon, Start Menu shortcut, optional Auto-Start with Windows, and clean Uninstaller (no admin UAC required).
- **Much Faster Real-Time Voice Typing:** `450ms` pause flush, `3.4s` mid-sentence streaming chunks, and non-blocking ordered Google STT thread pool.
- **Better Quiet-Mic Capture:** Auto-calibrating Adaptive VAD + Microphone Picker + Live Mic Level Bar in Settings.
- **Instant Hindi / Devanagari Typing:** Default `Instant Paste (Ctrl+V)` with native Win32 `CF_UNICODETEXT` clipboard (`<15ms` per sentence, zero dropped matras).
- **Pill Right-Click Menu:** Right-click the floating orb anytime for Mute, Cursor-Only / Always Type, Settings, Create Desktop Icon, and Quit.
