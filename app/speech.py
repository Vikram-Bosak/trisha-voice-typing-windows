"""Fast Free Google Speech Recognition engine (NO API KEY needed!).

v1.1.0 upgrades for Chrome-like speed & rock-solid laptop mic capture:
  - Auto-calibrating adaptive noise-floor VAD (captures quiet AND loud voices cleanly!)
  - Selectable microphone device (with list_input_devices())
  - Fast 450ms silence flush + 3.4s mid-sentence chunk flush on brief breath dips
  - Ordered background transcription pool (never blocks mic capture while Google responds!)
  - Clean automatic recovery if mic unplugs / switches
"""
from __future__ import annotations

import collections
from concurrent.futures import ThreadPoolExecutor
import queue
import threading
import time
from typing import Callable

SAMPLE_RATE = 16000
FRAME_MS = 50
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)  # 800 samples per 50ms chunk
PRE_ROLL_FRAMES = 8  # ~400ms pre-roll so first syllable is never clipped!


def list_input_devices() -> list[tuple[int | None, str]]:
    """Return available microphone input devices for the Settings dropdown."""
    out: list[tuple[int | None, str]] = [(None, "System Default Microphone")]
    try:
        import sounddevice as sd  # type: ignore
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                name = str(dev.get("name", f"Microphone {idx}"))
                out.append((idx, f"{name}"))
    except Exception:
        pass
    return out


class FreeSpeechEngine:
    def __init__(
        self,
        get_config: Callable[[], dict],
        is_allowed_to_type: Callable[[], bool],
        on_level: Callable[[float], None],
        on_speech_state: Callable[[bool], None],
        on_transcribing: Callable[[bool], None],
        on_text: Callable[[str], None],
        on_error: Callable[[str], None],
    ):
        self.get_config = get_config
        self.is_allowed_to_type = is_allowed_to_type
        self.on_level = on_level
        self.on_speech_state = on_speech_state
        self.on_transcribing = on_transcribing
        self.on_text = on_text
        self.on_error = on_error

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._order_thread: threading.Thread | None = None
        self._audio_q: queue.Queue[bytes] = queue.Queue(maxsize=80)
        self._results_q: queue.Queue = queue.Queue(maxsize=16)
        self._pool: ThreadPoolExecutor | None = None
        self._current_device: int | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="TrishaSTT")
        self._thread = threading.Thread(target=self._capture_loop, daemon=True, name="TrishaMicCapture")
        self._order_thread = threading.Thread(target=self._dispatch_loop, daemon=True, name="TrishaSTTOrder")
        self._thread.start()
        self._order_thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._pool:
            self._pool.shutdown(wait=False)
            self._pool = None

    def _capture_loop(self) -> None:
        try:
            import numpy as np  # type: ignore
            import sounddevice as sd  # type: ignore
        except Exception as e:
            self.on_error(f"Audio library missing: {e}")
            return

        def audio_cb(indata, frames, time_info, status):
            if self._stop.is_set():
                return
            try:
                pcm = indata.tobytes()
                try:
                    self._audio_q.put_nowait(pcm)
                except queue.Full:
                    pass
            except Exception:
                pass

        pre_roll: collections.deque[bytes] = collections.deque(maxlen=PRE_ROLL_FRAMES)
        phrase_buf: list[bytes] = []
        speaking = False
        speech_ms = 0
        silence_ms = 0
        last_level_ts = 0.0
        noise_floor = 0.004  # Continuously tracks ambient room noise

        while not self._stop.is_set():
            cfg = self.get_config()
            want_device = cfg.get("mic_device", None)
            self._current_device = want_device
            try:
                with sd.InputStream(
                    device=want_device,
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=FRAME_SAMPLES,
                    callback=audio_cb,
                ):
                    self.on_error("")
                    while not self._stop.is_set():
                        try:
                            pcm = self._audio_q.get(timeout=0.2)
                        except queue.Empty:
                            # Hot-switch microphone immediately if changed in Settings
                            if self.get_config().get("mic_device", None) != self._current_device:
                                break
                            continue

                        cfg = self.get_config()
                        if cfg.get("mic_device", None) != self._current_device:
                            break

                        if not cfg.get("enabled", True) or cfg.get("muted", False):
                            if speaking:
                                speaking = False
                                phrase_buf.clear()
                                self.on_speech_state(False)
                            self.on_level(0.0)
                            continue

                        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
                        rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                        # Responsive equalizer boost for quiet laptop microphones
                        gain_base = max(0.005, noise_floor * 2.2)
                        norm_level = min(1.0, max(0.0, (rms - noise_floor * 0.8) / (gain_base * 6.5)))

                        now = time.monotonic()
                        if now - last_level_ts >= 0.038:
                            last_level_ts = now
                            self.on_level(norm_level)

                        allowed = self.is_allowed_to_type()
                        if not allowed:
                            if speaking:
                                if speech_ms >= 180 and phrase_buf:
                                    self._submit_phrase(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                                speaking = False
                                phrase_buf.clear()
                                speech_ms = 0
                                silence_ms = 0
                                self.on_speech_state(False)
                            # Slowly adapt ambient noise floor when idle
                            noise_floor = noise_floor * 0.96 + min(rms, 0.015) * 0.04
                            pre_roll.append(pcm)
                            continue

                        auto_vad = bool(cfg.get("auto_vad", True))
                        if auto_vad:
                            threshold = max(0.0045, min(0.028, noise_floor * 2.6))
                        else:
                            threshold = float(cfg.get("vad_threshold", 0.009))

                        end_silence_ms = max(220, int(cfg.get("end_silence_ms", 320)))
                        flush_chunk_ms = int(float(cfg.get("flush_chunk_sec", 1.8)) * 1000)
                        max_phrase_ms = int(cfg.get("max_phrase_sec", 10)) * 1000
                        is_voice = rms >= threshold

                        if is_voice:
                            if not speaking:
                                speaking = True
                                phrase_buf = list(pre_roll)
                                speech_ms = 0
                                silence_ms = 0
                                self.on_speech_state(True)
                            phrase_buf.append(pcm)
                            speech_ms += FRAME_MS
                            silence_ms = 0

                            # Real-time: if user keeps speaking continuously, flush chunks periodically.
                            dur_ms = len(phrase_buf) * FRAME_MS
                            if dur_ms >= flush_chunk_ms and speech_ms >= 450:
                                self._submit_phrase(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                                # keep a tiny tail to avoid cutting the next word too hard
                                tail_keep = PRE_ROLL_FRAMES
                                phrase_buf = phrase_buf[-tail_keep:] if tail_keep > 0 else []
                                # mark as flushed but keep speaking; allow tail to grow into next chunk
                                speech_ms = 120
                                silence_ms = 0
                                # remain in speaking state
                        else:
                            if speaking:
                                phrase_buf.append(pcm)
                                silence_ms += FRAME_MS
                                dur_ms = len(phrase_buf) * FRAME_MS
                                # Fast flush on normal pause OR short breath dip after chunk window (real-time feel)
                                quick_flush = dur_ms >= max(900, int(flush_chunk_ms * 0.55)) and silence_ms >= 100
                                if silence_ms >= end_silence_ms or quick_flush:
                                    if speech_ms >= 120 or dur_ms >= 450:
                                        self._submit_phrase(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                                    phrase_buf.clear()
                                    speech_ms = 0
                                    silence_ms = 0
                                    if not quick_flush:
                                        speaking = False
                                        self.on_speech_state(False)
                                    # on quick_flush keep speaking=True so continuous speech feels real-time
                            else:
                                noise_floor = noise_floor * 0.96 + min(rms, 0.015) * 0.04
                                pre_roll.append(pcm)

                        if speaking and len(phrase_buf) * FRAME_MS >= max_phrase_ms:
                            self._submit_phrase(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                            phrase_buf = list(pre_roll)
                            speech_ms = 0
                            silence_ms = 0
            except Exception as e:
                self.on_error(f"Microphone error: {e}")
                time.sleep(1.5)

    def _submit_phrase(self, pcm_bytes: bytes, lang: str) -> None:
        if not self._pool or not pcm_bytes:
            return
        self.on_transcribing(True)
        fut = self._pool.submit(self._recognize_one, pcm_bytes, lang)
        try:
            self._results_q.put_nowait(fut)
        except queue.Full:
            pass

    def _recognize_one(self, pcm_bytes: bytes, lang: str) -> str:
        try:
            import speech_recognition as sr  # type: ignore
            recognizer = sr.Recognizer()
            recognizer.operation_timeout = 8
            audio = sr.AudioData(pcm_bytes, SAMPLE_RATE, 2)
            text = recognizer.recognize_google(audio, language=lang)
            return (text or "").strip()
        except Exception as e:
            name = type(e).__name__
            if name == "UnknownValueError":
                return ""
            if name == "RequestError":
                self.on_error(f"Network/Speech error: {e}")
            return ""

    def _dispatch_loop(self) -> None:
        """Emit recognized phrases strictly in spoken order without stalling mic capture!"""
        while not self._stop.is_set():
            try:
                fut = self._results_q.get(timeout=0.15)
            except queue.Empty:
                if self._results_q.empty():
                    self.on_transcribing(False)
                continue
            try:
                text = fut.result(timeout=8)
                if text:
                    self.on_text(text)
            except Exception:
                pass
            finally:
                if self._results_q.empty():
                    self.on_transcribing(False)
