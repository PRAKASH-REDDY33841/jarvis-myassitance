"""Audio device enumeration, native resampling, high-pass filtering, and RMS AGC utilities."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import sounddevice as sd

from utils.logger import get_logger

logger = get_logger("audio_manager")


@dataclass(frozen=True)
class AudioInputDevice:
    """Represents a selectable microphone input device."""

    index: int
    name: str
    max_input_channels: int
    default_samplerate: int
    hostapi_name: str = ""


def list_input_devices() -> List[AudioInputDevice]:
    """Return available audio input devices without raising on driver issues."""
    devices: List[AudioInputDevice] = []
    try:
        raw_devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        for idx, dev in enumerate(raw_devices):
            if int(dev.get("max_input_channels", 0)) > 0:
                host_idx = int(dev.get("hostapi", 0))
                host_name = ""
                if 0 <= host_idx < len(hostapis):
                    host_name = str(hostapis[host_idx].get("name", "")).strip()
                devices.append(
                    AudioInputDevice(
                        index=idx,
                        name=str(dev.get("name", f"Microphone {idx}")).strip(),
                        max_input_channels=int(dev.get("max_input_channels", 1)),
                        default_samplerate=int(dev.get("default_samplerate", 16000)),
                        hostapi_name=host_name,
                    )
                )
    except Exception as exc:
        logger.warning("Failed to query audio input devices: %s", exc)
    return devices


def get_default_input_device_index() -> Optional[int]:
    """Return the system default input device index if available."""
    try:
        default_in, _ = sd.default.device
        if default_in is not None and int(default_in) >= 0:
            return int(default_in)
    except Exception as exc:
        logger.warning("Could not determine default input device: %s", exc)
    return None


def get_preferred_input_device(device_index: Optional[int]) -> tuple[Optional[int], int]:
    """Resolve the best input device index and its native sample rate (preferring WASAPI)."""
    try:
        devices = list_input_devices()
        if device_index is not None:
            for d in devices:
                if d.index == device_index:
                    return d.index, max(16000, d.default_samplerate)
            return device_index, 16000

        default_idx = get_default_input_device_index()
        default_name = ""
        default_rate = 16000
        for d in devices:
            if d.index == default_idx:
                default_name = d.name.lower()
                default_rate = max(16000, d.default_samplerate)
                break

        # Upgrade MME default mic to its Windows WASAPI counterpart for cleaner low-latency capture
        if default_name:
            prefix = default_name.split("(")[0].strip()
            for d in devices:
                if "wasapi" in d.hostapi_name.lower() and prefix and prefix in d.name.lower():
                    return d.index, max(16000, d.default_samplerate)
        return default_idx, default_rate
    except Exception:
        return device_index, 16000


def compute_rms_level(pcm_bytes: bytes) -> float:
    """Compute normalized RMS amplitude in [0.0, 1.0] from 16-bit mono PCM bytes."""
    if not pcm_bytes:
        return 0.0
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return 0.0
    samples = np.frombuffer(pcm_bytes[:usable_len], dtype=np.int16)
    if samples.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) / 32768.0
    return min(1.0, max(0.0, rms * 4.5))


def resample_float32(audio: np.ndarray, src_rate: int, dst_rate: int = 16000) -> np.ndarray:
    """Resample mono float32 audio cleanly from src_rate to dst_rate."""
    if audio.size == 0 or src_rate == dst_rate or src_rate <= 0:
        return audio.astype(np.float32)

    # Clean integer block averaging for exact multiples (e.g., 48000 -> 16000)
    if src_rate % dst_rate == 0:
        factor = src_rate // dst_rate
        trim = (audio.size // factor) * factor
        if trim > 0:
            return audio[:trim].reshape(-1, factor).mean(axis=1).astype(np.float32)

    new_len = max(1, int(round(audio.size * (dst_rate / float(src_rate)))))
    old_x = np.linspace(0.0, 1.0, num=audio.size, endpoint=False)
    new_x = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
    return np.interp(new_x, old_x, audio).astype(np.float32)


def _highpass_80hz(audio: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """Remove sub-80 Hz laptop fan hum and DC offset with a 1st-order high-pass filter."""
    if audio.size < 4:
        return audio
    rc = 1.0 / (2.0 * np.pi * 80.0)
    dt = 1.0 / float(sample_rate)
    alpha = rc / (rc + dt)
    out = np.empty_like(audio)
    out[0] = 0.0
    diffs = np.diff(audio)
    # Vectorized recursive filter isn't trivial in pure numpy, loop on <=320k samples or decimated block
    prev_y = 0.0
    for idx in range(diffs.size):
        prev_y = alpha * (prev_y + float(diffs[idx]))
        out[idx + 1] = prev_y
    return out


def condition_audio_for_stt(
    pcm_bytes: bytes,
    src_rate: int = 16000,
    dst_rate: int = 16000,
    target_rms: float = 0.18,
    max_gain: float = 10.0,
) -> np.ndarray:
    """Resample, strip click transient & low hum, apply RMS AGC, and pad silence for STT."""
    if not pcm_bytes:
        return np.zeros(0, dtype=np.float32)
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return np.zeros(0, dtype=np.float32)

    audio = np.frombuffer(pcm_bytes[:usable_len], dtype=np.int16).astype(np.float32) / 32768.0
    if audio.size == 0:
        return audio

    audio = resample_float32(audio, src_rate=src_rate, dst_rate=dst_rate)

    # Skip first ~60ms mouse/keyboard click transient if recording is long enough
    skip_samples = int(0.06 * dst_rate)
    if audio.size > int(0.45 * dst_rate):
        audio = audio[skip_samples:]

    audio = audio - float(np.mean(audio))
    audio = _highpass_80hz(audio, sample_rate=dst_rate)

    # RMS-based AGC on active speech frames (ignores lone click spikes)
    abs_audio = np.abs(audio)
    p95 = float(np.percentile(abs_audio, 95))
    active_mask = abs_audio >= max(0.005, p95 * 0.25)
    speech_rms = float(np.sqrt(np.mean(audio[active_mask] ** 2))) if np.any(active_mask) else 0.0

    if speech_rms > 0.003:
        gain = min(max_gain, target_rms / speech_rms)
        if gain > 1.0:
            audio = np.tanh(audio * gain * 0.9) / 0.9
        audio = np.clip(audio, -0.98, 0.98)

    # Pad 0.15s lead and 0.25s tail silence so boundary syllables aren't clipped
    lead_pad = np.zeros(int(0.15 * dst_rate), dtype=np.float32)
    tail_pad = np.zeros(int(0.25 * dst_rate), dtype=np.float32)
    return np.concatenate([lead_pad, audio.astype(np.float32), tail_pad])


def float32_to_pcm16_bytes(audio: np.ndarray) -> bytes:
    """Convert normalized float32 audio in [-1.0, 1.0] back to 16-bit PCM bytes."""
    if audio.size == 0:
        return b""
    clipped = np.clip(audio, -1.0, 1.0)
    return (clipped * 32767.0).astype(np.int16).tobytes()


def normalize_pcm_to_float32(pcm_bytes: bytes, target_peak: float = 0.75, max_gain: float = 8.0) -> np.ndarray:
    """Backward-compatible wrapper applying studio mic conditioning at 16 kHz."""
    return condition_audio_for_stt(pcm_bytes, src_rate=16000, dst_rate=16000, max_gain=max_gain)
