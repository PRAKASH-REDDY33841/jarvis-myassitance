"""Offline speech recognition worker supporting Faster-Whisper (high-accuracy) and Vosk."""

from __future__ import annotations

from collections import deque
import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Iterable, List, Optional

import sounddevice as sd
from PySide6.QtCore import QThread, Signal

from utils.helpers import strip_wake_and_fillers
from utils.logger import get_logger
from voice.audio_manager import (
    compute_rms_level,
    condition_audio_for_stt,
    float32_to_pcm16_bytes,
    get_preferred_input_device,
)
from voice.wake_word import WakeWordDetector, contains_wake_word

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
logger = get_logger("speech_recognition")

BASE_WHISPER_PROMPT = (
    "JARVIS, Hey Jarvis, yes, no, cancel, confirm, okay, open Chrome, open WhatsApp, open YouTube, open Notepad, open Calculator, "
    "Chrome open cheyyi, WhatsApp open cheyyi, YouTube open cheyyi, Notepad open cheyyi, "
    "time entha, battery entha, volume penchu, volume tagginchu, "
    "login with, select, search for, send hi to, check battery, check CPU."
)


def build_whisper_prompt(custom_vocabulary: Optional[Iterable[str]] = None) -> str:
    """Build a focused Whisper initial_prompt enriched with clean user vocabulary and profile names."""
    terms: List[str] = []
    seen = set()

    def _add(term: str) -> None:
        cleaned = " ".join(term.strip().split())
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            terms.append(cleaned)

    for word in custom_vocabulary or ():
        _add(word)

    try:
        from commands.applications import load_chrome_profiles

        for prof in load_chrome_profiles():
            label = prof.gaia_name or (
                prof.display_name if prof.display_name and prof.display_name.lower() != "person 1" else ""
            )
            # Only add clean human names (avoid injecting raw email/domain tokens that cause Whisper hallucinations)
            if label and "@" not in label and "." not in label and len(label) <= 32:
                _add(label)
    except Exception:
        pass

    # Cap extra terms cleanly so Whisper prompt stays concise
    extra = ", ".join(terms[:12])
    if extra:
        return f"{BASE_WHISPER_PROMPT} Names: {extra}."
    return BASE_WHISPER_PROMPT


class SpeechRecognizerWorker(QThread):
    """Background worker capturing microphone audio and running offline STT."""

    partial_text = Signal(str)
    final_text = Signal(str)
    audio_level = Signal(float)
    silence_detected = Signal()
    listening_started = Signal()
    listening_stopped = Signal()
    wake_word_detected = Signal()
    barge_in_detected = Signal(str)  # "stop" | "voice"
    model_status = Signal(bool, str)
    error_occurred = Signal(str)

    def __init__(
        self,
        model_path: Path,
        engine: str = "faster_whisper",
        whisper_model_name: str = "base",
        whisper_compute_type: str = "int8",
        whisper_models_dir: Optional[Path] = None,
        language_mode: str = "en",
        listening_mode: str = "wake_word",
        custom_vocabulary: Optional[Iterable[str]] = None,
        sample_rate: int = 16000,
        block_size: int = 1600,
        device_index: Optional[int] = None,
        duplicate_cooldown_seconds: float = 1.5,
        silence_threshold: float = 0.025,
        end_of_speech_silence_seconds: float = 1.2,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.model_path = Path(model_path)
        self.engine = engine.lower().strip()
        self.whisper_model_name = whisper_model_name
        self.whisper_compute_type = whisper_compute_type
        self.whisper_models_dir = Path(whisper_models_dir) if whisper_models_dir else self.model_path.parent / "whisper"
        self.vosk_te_model_path = self.model_path.parent / "vosk-model-small-te-0.42"
        self.language_mode = language_mode.strip().lower()
        self.listening_mode = listening_mode.strip().lower()
        self.custom_vocabulary = list(custom_vocabulary or [])
        self.whisper_prompt = build_whisper_prompt(self.custom_vocabulary)
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.device_index = device_index
        self.duplicate_cooldown_seconds = duplicate_cooldown_seconds
        self.silence_threshold = silence_threshold
        self.end_of_speech_silence_seconds = end_of_speech_silence_seconds

        self._whisper_model = None
        self._vosk_model = None
        self._vosk_recognizer = None
        self._vosk_te_model = None
        self._vosk_te_recognizer = None
        self._wake_detector = WakeWordDetector(self.model_path, sample_rate=16000)
        self._active_engine: Optional[str] = None
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=128)

        self._running = False
        self._listening = False
        self._muted = False
        self._auto_stop_on_final = False
        self._hands_free_restart = False
        self._followup_until = 0.0
        self._awaiting_confirmation = False
        self._unmute_grace_until = 0.0
        self._muted_since = 0.0
        self._barge_in_queue: queue.Queue[bytes] = queue.Queue(maxsize=48)
        self._state_lock = threading.Lock()
        self._wake_event = threading.Event()

        self._last_text = ""
        self._last_text_time = 0.0

    def set_device_index(self, device_index: Optional[int]) -> None:
        """Update the selected microphone index and restart hands-free stream if active."""
        with self._state_lock:
            self.device_index = device_index
            self._hands_free_restart = True
        self._wake_event.set()

    def set_language_mode(self, mode: str) -> None:
        """Update speech language mode ('en', 'te', 'te-translate', 'vosk-te', or 'auto')."""
        with self._state_lock:
            self.language_mode = mode.strip().lower()
            self._hands_free_restart = True
        self._wake_event.set()

    def set_engine_mode(self, engine: str) -> None:
        """Switch speech engine between 'hybrid' (Google + Whisper fallback) and 'faster_whisper' (offline-only)."""
        with self._state_lock:
            self.engine = engine.strip().lower()

    def set_listening_mode(self, mode: str) -> None:
        """Switch between 'wake_word' (Hey Jarvis), 'continuous', and 'ptt'."""
        with self._state_lock:
            self.listening_mode = mode.strip().lower()
            self._listening = False
            self._followup_until = 0.0
            self._hands_free_restart = True
        self._wake_event.set()

    def open_followup_window(self, seconds: float = 10.0) -> None:
        """Allow the next utterance to be accepted without repeating the wake word."""
        with self._state_lock:
            self._followup_until = max(self._followup_until, time.monotonic() + seconds)

    def set_awaiting_confirmation(self, awaiting: bool) -> None:
        """Mark whether JARVIS is currently waiting for a yes/cancel confirmation reply."""
        with self._state_lock:
            self._awaiting_confirmation = bool(awaiting)
            if awaiting:
                self._followup_until = max(self._followup_until, time.monotonic() + 14.0)

    def is_in_followup(self) -> bool:
        """Return True if a follow-up listening window is currently active."""
        with self._state_lock:
            return time.monotonic() < self._followup_until

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute normal STT processing (while allowing barge-in checks during TTS)."""
        with self._state_lock:
            was_muted = self._muted
            self._muted = muted
            if muted:
                if not was_muted:
                    self._muted_since = time.monotonic()
                self._drain_audio_queue()
                self._drain_barge_in_queue()
                if self._vosk_recognizer is not None:
                    self._vosk_recognizer.Reset()
            elif was_muted:
                self._drain_audio_queue()
                self._drain_barge_in_queue()
                # Keep grace shorter when awaiting 'yes'/'cancel' so immediate replies aren't clipped
                grace = 0.18 if (self._awaiting_confirmation or time.monotonic() < self._followup_until) else 0.30
                self._unmute_grace_until = time.monotonic() + grace

    def _drain_barge_in_queue(self) -> None:
        while not self._barge_in_queue.empty():
            try:
                self._barge_in_queue.get_nowait()
            except queue.Empty:
                break

    def is_listening(self) -> bool:
        with self._state_lock:
            return self._listening

    def set_auto_stop_on_final(self, enabled: bool) -> None:
        """Configure whether listening automatically stops after one completed phrase."""
        with self._state_lock:
            self._auto_stop_on_final = enabled

    def start_listening(self, auto_stop_on_final: bool = False) -> None:
        """Begin capturing microphone audio in the worker thread."""
        with self._state_lock:
            if self._listening:
                return
            self._auto_stop_on_final = auto_stop_on_final
            self._drain_audio_queue()
            self._listening = True
        self._wake_event.set()

    def stop_listening(self) -> None:
        """Stop capturing audio and finalize transcription."""
        with self._state_lock:
            if not self._listening:
                return
            self._listening = False
        self._wake_event.set()

    def shutdown(self) -> None:
        """Gracefully stop listening and terminate the worker thread."""
        self._running = False
        with self._state_lock:
            self._listening = False
        self._wake_event.set()
        self.wait(3000)

    def _drain_audio_queue(self) -> None:
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _is_duplicate(self, text: str) -> bool:
        normalized = " ".join(text.lower().split())
        now = time.monotonic()
        if (
            normalized
            and normalized == self._last_text
            and (now - self._last_text_time) < self.duplicate_cooldown_seconds
        ):
            return True
        self._last_text = normalized
        self._last_text_time = now
        return False

    def _load_model(self) -> bool:
        if self._active_engine is not None:
            return True

        if self.engine in ("hybrid", "faster_whisper"):
            if self._try_load_whisper():
                self._active_engine = "faster_whisper"
                return True
            logger.warning("Falling back to Vosk offline model because Faster-Whisper could not load.")

        if self._try_load_vosk():
            self._active_engine = "vosk"
            return True

        msg = (
            f"No offline speech model found. Expected Whisper cache at '{self.whisper_models_dir}' "
            f"or Vosk model at '{self.model_path}'. Run 'python scripts/download_vosk_model.py'."
        )
        logger.error(msg)
        self.model_status.emit(False, msg)
        self.error_occurred.emit(msg)
        return False

    def _try_load_whisper(self) -> bool:
        try:
            from faster_whisper import WhisperModel

            self.whisper_models_dir.mkdir(parents=True, exist_ok=True)
            candidates = [self.whisper_model_name]
            for fallback in ("base.en", "tiny.en"):
                if fallback not in candidates:
                    candidates.append(fallback)

            for model_name in candidates:
                logger.info(
                    "Loading Faster-Whisper model '%s' (%s, threads=2) from %s",
                    model_name,
                    self.whisper_compute_type,
                    self.whisper_models_dir,
                )
                try:
                    try:
                        self._whisper_model = WhisperModel(
                            model_name,
                            device="cpu",
                            compute_type=self.whisper_compute_type,
                            cpu_threads=2,
                            num_workers=1,
                            download_root=str(self.whisper_models_dir),
                            local_files_only=True,
                        )
                    except Exception:
                        self._whisper_model = WhisperModel(
                            model_name,
                            device="cpu",
                            compute_type=self.whisper_compute_type,
                            cpu_threads=2,
                            num_workers=1,
                            download_root=str(self.whisper_models_dir),
                            local_files_only=False,
                        )
                    mode_label = (
                        f"Hybrid Speech Ready (en-IN/te-IN + Offline Whisper {model_name})"
                        if self.engine == "hybrid"
                        else f"Offline Faster-Whisper ({model_name}) ready • High-accuracy English"
                    )
                    self.model_status.emit(True, mode_label)
                    return True
                except Exception as inner_exc:
                    logger.warning("Faster-Whisper '%s' failed to load: %s", model_name, inner_exc)
                    self._whisper_model = None
            return False
        except Exception as exc:
            logger.warning("Faster-Whisper unavailable: %s", exc)
            return False

    def _try_load_vosk(self) -> bool:
        if not self.model_path.exists() or not any(self.model_path.iterdir()):
            return False
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            logger.info("Loading Vosk model from %s", self.model_path)
            self._vosk_model = Model(str(self.model_path))
            self._vosk_recognizer = KaldiRecognizer(self._vosk_model, self.sample_rate)
            self._vosk_recognizer.SetWords(False)
            self.model_status.emit(True, f"Vosk offline model loaded ({self.model_path.name})")
            return True
        except Exception as exc:
            logger.exception("Failed to load Vosk model: %s", exc)
            return False

    def _try_load_vosk_te(self) -> bool:
        if self._vosk_te_recognizer is not None:
            return True
        if not self.vosk_te_model_path.exists() or not any(self.vosk_te_model_path.iterdir()):
            msg = (
                f"Offline Vosk Telugu model not found at '{self.vosk_te_model_path}'. "
                "Run 'python scripts/download_vosk_model.py --variant te'."
            )
            self.error_occurred.emit(msg)
            return False
        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            logger.info("Loading Vosk Telugu model from %s", self.vosk_te_model_path)
            self._vosk_te_model = Model(str(self.vosk_te_model_path))
            self._vosk_te_recognizer = KaldiRecognizer(self._vosk_te_model, self.sample_rate)
            self._vosk_te_recognizer.SetWords(False)
            self.model_status.emit(True, "Offline Vosk Telugu (తెలుగు) ready")
            return True
        except Exception as exc:
            logger.exception("Failed to load Vosk Telugu model: %s", exc)
            self.error_occurred.emit(f"Failed to load Vosk Telugu model: {exc}")
            return False

    def run(self) -> None:
        """Main worker loop supporting PTT, Wake-Word ('Hey Jarvis'), and Continuous modes."""
        self._running = True
        self._load_model()

        while self._running:
            with self._state_lock:
                lmode = self.listening_mode
                self._hands_free_restart = False

            if lmode in ("wake_word", "continuous"):
                if not self._load_model():
                    time.sleep(1.0)
                    continue
                self._run_hands_free_loop(lmode)
                continue

            self._wake_event.wait(timeout=0.5)
            self._wake_event.clear()

            if not self._running:
                break

            if not self.is_listening():
                continue

            with self._state_lock:
                mode = self.language_mode

            if mode == "vosk-te":
                if not self._try_load_vosk_te():
                    with self._state_lock:
                        self._listening = False
                    self.listening_stopped.emit()
                    continue
                self._run_vosk_session(recognizer=self._vosk_te_recognizer)
                continue

            if not self._load_model():
                with self._state_lock:
                    self._listening = False
                self.listening_stopped.emit()
                continue

            if self._active_engine == "faster_whisper":
                self._run_whisper_session()
            else:
                self._run_vosk_session()

    def _open_input_stream(self, use_native_rate: bool = False, hands_free: bool = False) -> tuple[sd.RawInputStream, int]:
        def audio_callback(indata, frames, time_info, status) -> None:
            if status:
                logger.debug("Audio input status: %s", status)
            with self._state_lock:
                muted = self._muted
                active = True if hands_free else self._listening
                grace_until = self._unmute_grace_until
            if not active:
                return
            if muted:
                if hands_free:
                    try:
                        self._barge_in_queue.put_nowait(bytes(indata))
                    except queue.Full:
                        pass
                return
            if time.monotonic() < grace_until:
                return
            try:
                self._audio_queue.put_nowait(bytes(indata))
            except queue.Full:
                pass

        if use_native_rate:
            pref_dev, pref_rate = get_preferred_input_device(self.device_index)
            pref_block = max(800, int(pref_rate * 0.1))
            try:
                stream = sd.RawInputStream(
                    samplerate=pref_rate,
                    blocksize=pref_block,
                    device=pref_dev,
                    dtype="int16",
                    channels=1,
                    callback=audio_callback,
                )
                return stream, pref_rate
            except Exception as exc:
                logger.debug("Native capture (%s @ %d Hz) fallback to 16 kHz: %s", pref_dev, pref_rate, exc)

        stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            device=self.device_index,
            dtype="int16",
            channels=1,
            callback=audio_callback,
        )
        return stream, self.sample_rate

    def _transcribe_with_google_speech(self, audio_float, mode: str) -> Optional[str]:
        """Use free, keyless Google Web Speech (en-IN / te-IN) when online; return None if offline/failed."""
        try:
            import speech_recognition as sr

            pcm16 = float32_to_pcm16_bytes(audio_float)
            if not pcm16:
                return None
            recognizer = sr.Recognizer()
            audio_data = sr.AudioData(pcm16, 16000, 2)
            google_lang = "te-IN" if mode == "te" else "en-IN"
            text = recognizer.recognize_google(audio_data, language=google_lang)
            cleaned = str(text).strip()
            if cleaned:
                logger.info("Transcribed via Google Speech (%s): %s", google_lang, cleaned)
                return cleaned
        except Exception as exc:
            logger.debug("Google Speech unavailable/unrecognized (%s); falling back to offline Whisper.", exc)
        return None

    def _run_whisper_session(self) -> None:
        assert self._whisper_model is not None
        self._drain_audio_queue()

        try:
            stream, capture_rate = self._open_input_stream(use_native_rate=True)
        except Exception as exc:
            msg = (
                f"Microphone error: {exc}. "
                "Check Windows microphone permissions and that a microphone is connected."
            )
            logger.exception(msg)
            with self._state_lock:
                self._listening = False
            self.error_occurred.emit(msg)
            self.listening_stopped.emit()
            return

        logger.info("Listening started [capture=%d Hz] (device=%s)", capture_rate, self.device_index)
        self.listening_started.emit()
        self.partial_text.emit("Listening... Speak clearly")

        recorded_pcm = bytearray()
        speech_detected = False
        speech_started_at = 0.0
        last_speech_at = 0.0
        session_started_at = time.monotonic()
        noise_samples: List[float] = []

        try:
            with stream:
                while self._running and self.is_listening():
                    now = time.monotonic()
                    if now - session_started_at > 20.0:
                        logger.info("Max capture window (20s) reached; finalizing.")
                        break

                    try:
                        chunk = self._audio_queue.get(timeout=0.08)
                    except queue.Empty:
                        if (
                            self._auto_stop_on_final
                            and speech_detected
                            and (now - speech_started_at) >= 0.25
                            and (now - last_speech_at) >= self.end_of_speech_silence_seconds
                        ):
                            break
                        continue

                    recorded_pcm.extend(chunk)
                    level = compute_rms_level(chunk)
                    self.audio_level.emit(level)

                    if len(noise_samples) < 4:
                        noise_samples.append(level)
                    ambient = min(noise_samples) if noise_samples else 0.0
                    active_threshold = max(self.silence_threshold, ambient * 2.2)

                    if level >= active_threshold:
                        if not speech_detected:
                            speech_detected = True
                            speech_started_at = now
                            self.partial_text.emit("Hearing speech...")
                        last_speech_at = now
                    elif (
                        self._auto_stop_on_final
                        and speech_detected
                        and (now - speech_started_at) >= 0.25
                        and (now - last_speech_at) >= self.end_of_speech_silence_seconds
                    ):
                        break
        except Exception as exc:
            msg = f"Audio stream interrupted: {exc}"
            logger.exception(msg)
            self.error_occurred.emit(msg)
        finally:
            with self._state_lock:
                self._listening = False
            self.audio_level.emit(0.0)

        # Transcribe captured PCM buffer offline with Faster-Whisper
        if not recorded_pcm or not speech_detected:
            self.partial_text.emit("")
            self.silence_detected.emit()
            self.listening_stopped.emit()
            logger.info("Listening stopped (silence)")
            return

        self.partial_text.emit("Transcribing...")
        try:
            audio_float = condition_audio_for_stt(bytes(recorded_pcm), src_rate=capture_rate, dst_rate=16000)
            transcript = self._transcribe_audio_float(audio_float)
            self.partial_text.emit("")
            if transcript and not self._is_duplicate(transcript):
                self.final_text.emit(transcript)
            else:
                self.silence_detected.emit()
        except Exception as exc:
            msg = f"Speech transcription error: {exc}"
            logger.exception(msg)
            self.partial_text.emit("")
            self.error_occurred.emit(msg)
        finally:
            self.listening_stopped.emit()
            logger.info("Listening stopped [Whisper]")

    def _transcribe_audio_float(self, audio_float, awaiting_confirmation: bool = False) -> str:
        """Transcribe conditioned 16 kHz float32 audio using Hybrid Google Speech or offline Whisper/Vosk."""
        with self._state_lock:
            mode = self.language_mode
            engine_mode = self.engine

        if mode == "vosk-te" and self._try_load_vosk_te():
            assert self._vosk_te_recognizer is not None
            self._vosk_te_recognizer.Reset()
            pcm16 = float32_to_pcm16_bytes(audio_float)
            for off in range(0, len(pcm16), 4000):
                self._vosk_te_recognizer.AcceptWaveform(pcm16[off : off + 4000])
            return str(json.loads(self._vosk_te_recognizer.FinalResult()).get("text", "")).strip()

        if engine_mode == "hybrid" and mode in ("en", "te", "auto"):
            google_text = self._transcribe_with_google_speech(audio_float, mode)
            if google_text:
                return google_text

        if awaiting_confirmation and mode not in ("te", "te-translate", "vosk-te"):
            confirm_hit = self._wake_detector.detect_confirmation_pcm16(float32_to_pcm16_bytes(audio_float))
            if confirm_hit:
                logger.info("Transcribed confirmation via offline Vosk grammar: %s", confirm_hit)
                return confirm_hit

        if self._whisper_model is None:
            return ""

        if mode == "te":
            lang, task, prompt = "te", "transcribe", None
        elif mode == "te-translate":
            lang, task, prompt = "te", "translate", self.whisper_prompt
        elif mode == "auto":
            lang, task, prompt = None, "transcribe", self.whisper_prompt
        elif awaiting_confirmation:
            lang, task, prompt = "en", "transcribe", "Yes, yeah, yep, ok, okay, sure, confirm, no, nope, cancel, stop."
        else:
            lang, task, prompt = "en", "transcribe", self.whisper_prompt

        vad_params = {"min_speech_duration_ms": 120, "min_silence_duration_ms": 250} if awaiting_confirmation else {"min_silence_duration_ms": 400}
        segments, _info = self._whisper_model.transcribe(
            audio_float,
            language=lang,
            task=task,
            beam_size=5,
            vad_filter=True,
            vad_parameters=vad_params,
            initial_prompt=prompt,
            condition_on_previous_text=False,
        )
        return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

    @staticmethod
    def _play_wake_chime() -> None:
        try:
            import winsound

            winsound.Beep(880, 60)
            winsound.Beep(1175, 80)
        except Exception:
            pass

    def _run_hands_free_loop(self, lmode: str) -> None:
        """Continuously monitor mic using lightweight RMS VAD + wake-word gate."""
        self._drain_audio_queue()
        try:
            stream, capture_rate = self._open_input_stream(use_native_rate=True, hands_free=True)
        except Exception as exc:
            msg = f"Hands-free microphone error: {exc}"
            logger.exception(msg)
            self.error_occurred.emit(msg)
            time.sleep(1.5)
            return

        logger.info("Hands-free listening active [mode=%s, rate=%d Hz]", lmode, capture_rate)
        if lmode == "wake_word":
            self._wake_detector.is_available()
            self.partial_text.emit("Hands-free ready: say 'Hey Jarvis ...'")
        else:
            self.partial_text.emit("Hands-free continuous listening active...")

        pre_roll: deque[bytes] = deque(maxlen=4)
        noise_window: deque[float] = deque(maxlen=15)
        utterance = bytearray()
        in_speech = False
        speech_started_at = 0.0
        last_speech_at = 0.0
        vad_floor = min(self.silence_threshold, 0.014)
        barge_pcm = bytearray()
        barge_last_check = 0.0
        barge_speaker_levels: deque[float] = deque(maxlen=8)
        barge_loud_streak = 0

        try:
            with stream:
                while self._running:
                    with self._state_lock:
                        if self._hands_free_restart or self.listening_mode != lmode:
                            break
                        muted = self._muted
                        muted_since = self._muted_since
                        in_followup = time.monotonic() < self._followup_until

                    if muted:
                        utterance.clear()
                        in_speech = False
                        self._drain_audio_queue()
                        try:
                            bchunk = self._barge_in_queue.get(timeout=0.08)
                        except queue.Empty:
                            continue

                        now = time.monotonic()
                        # Let first 0.55s establish speaker echo baseline before checking barge-in
                        blevel = compute_rms_level(bchunk)
                        if (now - muted_since) < 0.55:
                            barge_speaker_levels.append(blevel)
                            barge_pcm.clear()
                            barge_loud_streak = 0
                            continue

                        barge_pcm.extend(bchunk)
                        max_barge_bytes = int(capture_rate * 2 * 1.4)
                        if len(barge_pcm) > max_barge_bytes:
                            del barge_pcm[: len(barge_pcm) - max_barge_bytes]

                        speaker_floor = max(barge_speaker_levels) if barge_speaker_levels else 0.20
                        if blevel < max(0.75, speaker_floor * 2.8):
                            barge_speaker_levels.append(blevel)
                            barge_loud_streak = 0
                        else:
                            barge_loud_streak += 1

                        triggered_reason: Optional[str] = None
                        if barge_loud_streak >= 6:
                            triggered_reason = "voice"
                        elif (now - barge_last_check) >= 0.40 and len(barge_pcm) >= int(capture_rate * 2 * 0.45):
                            barge_last_check = now
                            cond = condition_audio_for_stt(bytes(barge_pcm), src_rate=capture_rate, dst_rate=16000)
                            hit = self._wake_detector.detect_barge_in_pcm16(float32_to_pcm16_bytes(cond))
                            if hit == "stop":
                                triggered_reason = "stop"
                            elif hit == "wake":
                                triggered_reason = "voice"

                        if triggered_reason:
                            logger.info("Voice barge-in detected (%s) — interrupting TTS", triggered_reason)
                            barge_pcm.clear()
                            barge_loud_streak = 0
                            barge_speaker_levels.clear()
                            self._drain_barge_in_queue()
                            self.barge_in_detected.emit(triggered_reason)
                        continue

                    barge_pcm.clear()
                    barge_loud_streak = 0
                    barge_speaker_levels.clear()

                    try:
                        chunk = self._audio_queue.get(timeout=0.1)
                    except queue.Empty:
                        now = time.monotonic()
                        if (
                            in_speech
                            and (now - speech_started_at) >= 0.25
                            and (now - last_speech_at) >= self.end_of_speech_silence_seconds
                        ):
                            self._finalize_hands_free_utterance(
                                bytes(utterance), capture_rate, lmode, in_followup
                            )
                            utterance.clear()
                            in_speech = False
                            self.audio_level.emit(0.0)
                        continue

                    now = time.monotonic()
                    level = compute_rms_level(chunk)
                    self.audio_level.emit(level if in_speech else level * 0.4)

                    if not in_speech:
                        pre_roll.append(chunk)
                        noise_window.append(level)
                        ambient = min(noise_window) if noise_window else 0.0
                        threshold = max(vad_floor, ambient * 2.0)
                        if level >= threshold:
                            in_speech = True
                            speech_started_at = now
                            last_speech_at = now
                            utterance.clear()
                            for p in pre_roll:
                                utterance.extend(p)
                            if in_followup or lmode == "continuous":
                                self.listening_started.emit()
                                self.partial_text.emit("Hearing command...")
                    else:
                        utterance.extend(chunk)
                        ambient = min(noise_window) if noise_window else 0.0
                        threshold = max(vad_floor, ambient * 1.9)
                        if level >= threshold:
                            last_speech_at = now

                        if (now - speech_started_at) >= 16.0 or (
                            (now - speech_started_at) >= 0.25
                            and (now - last_speech_at) >= self.end_of_speech_silence_seconds
                        ):
                            self._finalize_hands_free_utterance(
                                bytes(utterance), capture_rate, lmode, in_followup
                            )
                            utterance.clear()
                            in_speech = False
                            self.audio_level.emit(0.0)
        except Exception as exc:
            logger.exception("Hands-free stream error: %s", exc)
            self.error_occurred.emit(f"Hands-free mic interrupted: {exc}")
            time.sleep(1.0)

    def _finalize_hands_free_utterance(
        self, pcm_bytes: bytes, capture_rate: int, lmode: str, in_followup: bool
    ) -> None:
        if len(pcm_bytes) < int(capture_rate * 2 * 0.25):
            return

        audio_float = condition_audio_for_stt(pcm_bytes, src_rate=capture_rate, dst_rate=16000)
        with self._state_lock:
            lang_mode = self.language_mode
            awaiting_confirmation = self._awaiting_confirmation

        if lmode == "wake_word" and not in_followup:
            # Fast offline Vosk wake-word gate (avoids sending background chatter online)
            vosk_available = self._wake_detector.is_available()
            if vosk_available and lang_mode not in ("te", "te-translate", "vosk-te"):
                pcm16 = float32_to_pcm16_bytes(audio_float)
                if not self._wake_detector.detect_in_pcm16(pcm16):
                    logger.debug("Ignored speech without wake word")
                    return

        self.partial_text.emit("Transcribing...")
        transcript = self._transcribe_audio_float(audio_float, awaiting_confirmation=awaiting_confirmation)
        if not transcript:
            self.partial_text.emit(
                "Hands-free ready: say 'Hey Jarvis ...'" if lmode == "wake_word" else "Hands-free listening..."
            )
            return

        if lmode == "wake_word" and not in_followup:
            if not contains_wake_word(transcript):
                if not self._wake_detector.is_available() or lang_mode in ("te", "te-translate", "vosk-te"):
                    self.partial_text.emit("Hands-free ready: say 'Hey Jarvis ...'")
                    return

        # If user only said "Hey Jarvis" -> trigger audible & visual wake acknowledgement
        if lmode == "wake_word" and strip_wake_and_fillers(transcript) == "":
            self.open_followup_window(12.0)
            self._play_wake_chime()
            self.wake_word_detected.emit()
            self.listening_started.emit()
            self.partial_text.emit("Yes? Listening for your command...")
            return

        with self._state_lock:
            self._followup_until = 0.0
            self._awaiting_confirmation = False
        self.partial_text.emit("")
        if not self._is_duplicate(transcript):
            self.final_text.emit(transcript)

    def _run_vosk_session(self, recognizer=None) -> None:
        active_recognizer = recognizer or self._vosk_recognizer
        assert active_recognizer is not None
        active_recognizer.Reset()
        self._drain_audio_queue()

        try:
            stream, _capture_rate = self._open_input_stream(use_native_rate=False)
        except Exception as exc:
            msg = (
                f"Microphone error: {exc}. "
                "Check Windows microphone permissions and that a microphone is connected."
            )
            logger.exception(msg)
            with self._state_lock:
                self._listening = False
            self.error_occurred.emit(msg)
            self.listening_stopped.emit()
            return

        logger.info("Listening started [Vosk] (device=%s)", self.device_index)
        self.listening_started.emit()
        emitted_in_session = False

        try:
            with stream:
                while self._running and self.is_listening():
                    try:
                        data = self._audio_queue.get(timeout=0.1)
                    except queue.Empty:
                        continue

                    level = compute_rms_level(data)
                    self.audio_level.emit(level)

                    if active_recognizer.AcceptWaveform(data):
                        result = json.loads(active_recognizer.Result())
                        text = str(result.get("text", "")).strip()
                        if text and not self._is_duplicate(text):
                            emitted_in_session = True
                            self.final_text.emit(text)
                            if self._auto_stop_on_final:
                                with self._state_lock:
                                    self._listening = False
                                break
                    else:
                        partial = json.loads(active_recognizer.PartialResult())
                        ptext = str(partial.get("partial", "")).strip()
                        if ptext:
                            self.partial_text.emit(ptext)
        except Exception as exc:
            msg = f"Audio stream interrupted: {exc}"
            logger.exception(msg)
            self.error_occurred.emit(msg)
        finally:
            try:
                final_payload = json.loads(active_recognizer.FinalResult())
                trailing = str(final_payload.get("text", "")).strip()
                if trailing and not self._is_duplicate(trailing):
                    emitted_in_session = True
                    self.final_text.emit(trailing)
                elif not emitted_in_session:
                    self.silence_detected.emit()
            except Exception as exc:
                logger.warning("Failed to flush final Vosk result: %s", exc)

            with self._state_lock:
                self._listening = False
            self.audio_level.emit(0.0)
            self.listening_stopped.emit()
            logger.info("Listening stopped [Vosk]")
