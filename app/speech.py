"""Free Google Speech Recognition engine (NO API KEY needed!).

Uses `sounddevice` + `numpy` (reliable prebuilt Windows wheels — no PyAudio C++ build errors!)
to capture 16 kHz mono PCM, drive the live 28-bar equalizer RMS meter, run local energy-based
VAD (Voice Activity Detection), and transcribe spoken phrases with `SpeechRecognition`'s free
`recognize_google()` endpoint (works excellently for hi-IN, en-IN, en-US).
"""
from __future__ import annotations

import collections
import queue
import threading
import time
from typing import Callable

SAMPLE_RATE = 16000
FRAME_MS = 60
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)  # 960 samples per 60ms chunk
PRE_ROLL_FRAMES = 6  # ~360ms pre-roll so the first syllable is never clipped!


class FreeSpeechEngine:
    """Always-on microphone listener with cursor-gated transcription & RMS equalizer feed."""

    def __init__(
        self,
        get_config: Callable[[], dict],
        is_allowed_to_type: Callable[[], bool],
        on_level: Callable[[float], None],
        on_speech_state: Callable[[bool], None],
        on_text: Callable[[str], None],
        on_error: Callable[[str], None],
    ):
        self.get_config = get_config
        self.is_allowed_to_type = is_allowed_to_type
        self.on_level = on_level
        self.on_speech_state = on_speech_state
        self.on_text = on_text
        self.on_error = on_error

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._rec_thread: threading.Thread | None = None
        self._audio_q: queue.Queue[bytes] = queue.Queue(maxsize=40)
        self._work_q: queue.Queue[tuple[bytes, str]] = queue.Queue(maxsize=12)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._capture_loop, daemon=True, name="TrishaMicCapture")
        self._rec_thread = threading.Thread(target=self._recognize_loop, daemon=True, name="TrishaGoogleSTT")
        self._thread.start()
        self._rec_thread.start()

    def stop(self) -> None:
        self._stop.set()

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

        while not self._stop.is_set():
            try:
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=FRAME_SAMPLES,
                    callback=audio_cb,
                ):
                    self.on_error("")  # Clear previous mic errors once opened
                    while not self._stop.is_set():
                        try:
                            pcm = self._audio_q.get(timeout=0.25)
                        except queue.Empty:
                            continue

                        cfg = self.get_config()
                        if not cfg.get("enabled", True) or cfg.get("muted", False):
                            if speaking:
                                speaking = False
                                phrase_buf.clear()
                                self.on_speech_state(False)
                            self.on_level(0.0)
                            continue

                        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
                        rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                        norm_level = min(1.0, rms * 6.5)

                        now = time.monotonic()
                        if now - last_level_ts >= 0.045:
                            last_level_ts = now
                            self.on_level(norm_level)

                        allowed = self.is_allowed_to_type()
                        if not allowed:
                            if speaking:
                                # Flush whatever was said right before cursor left if meaningful
                                if speech_ms >= 240 and phrase_buf:
                                    self._enqueue(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                                speaking = False
                                phrase_buf.clear()
                                speech_ms = 0
                                silence_ms = 0
                                self.on_speech_state(False)
                            pre_roll.append(pcm)
                            continue

                        threshold = float(cfg.get("vad_threshold", 0.018))
                        end_silence_ms = int(cfg.get("end_silence_ms", 750))
                        max_phrase_ms = int(cfg.get("max_phrase_sec", 18)) * 1000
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
                        else:
                            if speaking:
                                phrase_buf.append(pcm)
                                silence_ms += FRAME_MS
                                if silence_ms >= end_silence_ms:
                                    if speech_ms >= 220:
                                        self._enqueue(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                                    speaking = False
                                    phrase_buf.clear()
                                    speech_ms = 0
                                    silence_ms = 0
                                    self.on_speech_state(False)
                            else:
                                pre_roll.append(pcm)

                        if speaking and len(phrase_buf) * FRAME_MS >= max_phrase_ms:
                            self._enqueue(b"".join(phrase_buf), str(cfg.get("language", "hi-IN")))
                            phrase_buf.clear()
                            speech_ms = 0
                            silence_ms = 0
            except Exception as e:
                self.on_error(f"Microphone error: {e}")
                time.sleep(2.0)

    def _enqueue(self, pcm_bytes: bytes, lang: str) -> None:
        try:
            self._work_q.put_nowait((pcm_bytes, lang))
        except queue.Full:
            pass

    def _recognize_loop(self) -> None:
        try:
            import speech_recognition as sr  # type: ignore
        except Exception as e:
            self.on_error(f"SpeechRecognition missing: {e}")
            return

        recognizer = sr.Recognizer()
        while not self._stop.is_set():
            try:
                pcm_bytes, lang = self._work_q.get(timeout=0.3)
            except queue.Empty:
                continue

            if not pcm_bytes:
                continue

            try:
                audio = sr.AudioData(pcm_bytes, SAMPLE_RATE, 2)
                text = recognizer.recognize_google(audio, language=lang)
                if text and text.strip():
                    self.on_text(text.strip())
            except sr.UnknownValueError:
                # Silence or unclear murmur — silently ignore
                pass
            except sr.RequestError as e:
                self.on_error(f"Internet/Google Speech error: {e}")
            except Exception as e:
                self.on_error(f"Speech error: {e}")
