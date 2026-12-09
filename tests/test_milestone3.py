"""Milestone 3 unit tests: Mic DSP/AGC, Hybrid STT, Ollama client, Offline AI fallback, and context."""

from __future__ import annotations

import numpy as np

from ai.fallback import OfflineFallbackAI
from ai.ollama_client import OllamaClient
from core.conversation import ConversationManager
from voice.audio_manager import condition_audio_for_stt, float32_to_pcm16_bytes


def test_condition_audio_resamples_48k_and_boosts_quiet_speech_past_click_spike() -> None:
    # 1 second at 48 kHz: initial 20ms click spike + quiet 440 Hz speech tone
    t = np.linspace(0, 1.0, 48000, endpoint=False)
    signal = (np.sin(2 * np.pi * 440.0 * t) * 1800).astype(np.int16)
    signal[100:130] = 24000  # mouse click spike in first 60ms

    conditioned = condition_audio_for_stt(signal.tobytes(), src_rate=48000, dst_rate=16000)
    # 0.94s active + 0.15s lead + 0.25s tail at 16 kHz (~21,440 samples)
    assert 20000 <= conditioned.size <= 23000
    speech_rms = float(np.sqrt(np.mean(conditioned[2400:-4000] ** 2)))
    assert speech_rms > 0.08  # Quiet speech boosted cleanly despite initial click

    pcm_back = float32_to_pcm16_bytes(conditioned)
    assert len(pcm_back) == conditioned.size * 2


def test_offline_fallback_ai_covers_dev_topics_errors_and_summaries() -> None:
    ai = OfflineFallbackAI()

    assert "decorator" in ai.respond("Explain Python decorators").lower()
    assert "closure" in ai.respond("What is a JavaScript closure?").lower()
    assert "join" in ai.respond("Explain SQL joins").lower()
    assert "usestate" in ai.respond("How do React hooks work?").lower()
    assert "modulenotfounderror" in ai.respond("Fix ModuleNotFoundError: No module named foo").lower()
    assert "big-o" in ai.respond("Give me coding interview prep tips").lower()

    summary = ai.respond("summarize: First point about Python. Middle detail here. Final conclusion here.")
    assert "Summary" in summary


def test_ollama_client_handles_running_missing_and_offline(monkeypatch) -> None:
    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict:
            return self._payload

    # 1. Running with models
    monkeypatch.setattr("shutil.which", lambda _name: "ollama.exe")
    monkeypatch.setattr(
        "requests.get",
        lambda *_a, **_kw: _FakeResp({"models": [{"name": "llama3.2:3b"}]}),
    )
    monkeypatch.setattr(
        "requests.post",
        lambda *_a, **_kw: _FakeResp({"message": {"content": "Hello from local Ollama!"}}),
    )

    client = OllamaClient(model="llama3.2:3b")
    st = client.get_status()
    assert st.running is True
    assert st.selected_model == "llama3.2:3b"
    assert client.chat([{"role": "user", "content": "hi"}]) == "Hello from local Ollama!"

    # 2. Offline / unreachable -> graceful fallback (returns None, does not crash)
    def _raise(*_a, **_kw):
        raise ConnectionError("refused")

    monkeypatch.setattr("requests.get", _raise)
    st_off = client.get_status()
    assert st_off.running is False
    assert client.chat([{"role": "user", "content": "hi"}]) is None


def test_conversation_manager_maintains_and_clears_context(monkeypatch) -> None:
    def _raise(*_a, **_kw):
        raise ConnectionError("offline")

    monkeypatch.setattr("requests.get", _raise)
    convo = ConversationManager(ollama_client=OllamaClient(), llm_enabled=True, max_turns=4)

    r1, _ = convo.reply("Explain Python decorators")
    assert "decorator" in r1.lower()

    r2, _ = convo.reply("What did I ask earlier?")
    assert "Explain Python decorators" in r2

    assert len(convo.get_history()) == 4
    convo.clear()
    assert convo.get_history() == []


def test_wake_word_detection_and_followup_window(tmp_path) -> None:
    import time
    from voice.speech_recognition import SpeechRecognizerWorker
    from voice.wake_word import contains_stop_phrase, contains_wake_word, is_exact_stop_command

    assert contains_wake_word("Hey Jarvis open Chrome") is True
    assert contains_wake_word("jarvis close the app") is True
    assert contains_wake_word("open notepad") is False

    assert contains_stop_phrase("stop") is True
    assert is_exact_stop_command("stop") is True
    assert is_exact_stop_command("stop talking") is True
    assert is_exact_stop_command("stop is open youtube and search prabhas") is False
    assert contains_stop_phrase("be quiet") is True
    assert contains_stop_phrase("open notepad") is False

    worker = SpeechRecognizerWorker(model_path=tmp_path, listening_mode="wake_word")
    assert worker._followup_until == 0.0
    worker.open_followup_window(5.0)
    assert worker._followup_until > time.monotonic()
    worker.set_listening_mode("continuous")
    assert worker.listening_mode == "continuous"


def test_assistant_barge_in_stops_tts_immediately(tmp_path) -> None:
    import threading
    from core.assistant import AssistantState, JarvisAssistant
    from voice.speech_recognition import SpeechRecognizerWorker
    from voice.text_to_speech import TextToSpeechManager

    class _SlowFakeTts:
        def __init__(self) -> None:
            self.purged = False

        def configure(self, *_a) -> None:
            pass

        def speak(self, text: str, cancel_event: threading.Event) -> None:
            pass

        def purge(self) -> None:
            self.purged = True

        def close(self) -> None:
            pass

    speech = SpeechRecognizerWorker(model_path=tmp_path / "missing_model", listening_mode="wake_word")
    tts = TextToSpeechManager(backend_factory=_SlowFakeTts)
    assistant = JarvisAssistant(speech_worker=speech, tts_manager=tts)
    try:
        assistant._on_barge_in("stop")
        assert assistant.state == AssistantState.IDLE

        assistant._on_barge_in("voice")
        assert assistant.state == AssistantState.LISTENING
        assert speech.is_in_followup() is True
    finally:
        tts.shutdown()


def test_thank_you_and_personalized_user_name_responses(tmp_path) -> None:
    import threading
    from core.assistant import JarvisAssistant
    from voice.speech_recognition import SpeechRecognizerWorker
    from voice.text_to_speech import TextToSpeechManager

    spoken_log: list[str] = []

    class _RecordingTts:
        def configure(self, *_a) -> None:
            pass

        def speak(self, text: str, cancel_event: threading.Event) -> None:
            spoken_log.append(text)

        def purge(self) -> None:
            pass

        def close(self) -> None:
            pass

    speech = SpeechRecognizerWorker(model_path=tmp_path / "missing_model", listening_mode="wake_word")
    tts = TextToSpeechManager(backend_factory=_RecordingTts)
    assistant = JarvisAssistant(speech_worker=speech, tts_manager=tts, user_name="Prakash")
    try:
        for phrase in (
            "thank you",
            "Thank you. Thank you.",
            "Hey Jarvis, thankyou",
            "thanks a lot",
            "thank you so much for helping me",
            "is always thank you",
            "i appreciate it",
            "dhanyavadalu",
        ):
            reply, spoken = assistant._generate_response(phrase)
            assert "Prakash" in reply and "welcome" in reply.lower(), phrase
            assert "pleasure" in reply.lower(), phrase
            assert "Prakash" in spoken, phrase

        # Gratitude with an action verb must NOT hijack real commands
        from utils.helpers import is_thank_you_phrase
        assert is_thank_you_phrase("thank you and open notepad") is False

        # Changing name dynamically ("call me ...") must not dial WhatsApp
        reply_set, _ = assistant._generate_response("call me Madhav")
        assert "Madhav" in reply_set
        assert assistant.user_name == "Madhav"

        reply_ask, _ = assistant._generate_response("what is my name")
        assert "Madhav" in reply_ask

        reply_thanks2, _ = assistant._generate_response("thank you")
        assert "Madhav" in reply_thanks2

        # Direct OfflineFallbackAI gratitude fallback also addresses user by name
        ai = OfflineFallbackAI()
        assert "Prakash" in ai.respond("thank you", user_name="Prakash")
    finally:
        tts.shutdown()


def test_confirmation_recognition_prompt_and_safety_variants(tmp_path) -> None:
    import numpy as np
    from core.safety import SafetyGuard
    from core.types import CommandResult, PendingAction
    from voice.speech_recognition import SpeechRecognizerWorker, build_whisper_prompt

    # Prompt must not embed raw email tokens that trigger Whisper hallucinations
    prompt = build_whisper_prompt(["Praveen", "Prakash"])
    assert "@" not in prompt
    assert ".sse" not in prompt.lower()

    # Confirmation fallback uses constrained offline grammar cleanly when Google returns None
    worker = SpeechRecognizerWorker(model_path=tmp_path / "missing_model", engine="hybrid", listening_mode="wake_word")
    worker.set_awaiting_confirmation(True)
    assert worker.is_in_followup() is True
    worker._transcribe_with_google_speech = lambda _a, _m: None  # type: ignore[method-assign]
    worker._wake_detector.detect_confirmation_pcm16 = lambda _pcm: "yes"  # type: ignore[method-assign]
    assert worker._transcribe_audio_float(np.zeros(4000, dtype=np.float32), awaiting_confirmation=True) == "yes"

    # SafetyGuard accepts common STT / spoken confirmation phrases
    executed: list[bool] = []
    guard = SafetyGuard()
    for reply_phrase in ("yes", "yes please", "i told yes", "yeah sure", "ok confirm", "avunu"):
        guard.clear_pending()
        executed.clear()
        guard.request_confirmation(
            PendingAction(
                action_id="whatsapp_call",
                description="Open WhatsApp and start a voice call with Ram Charan",
                callback=lambda: (executed.append(True), CommandResult(handled=True, success=True, response_text="Calling"))[1],
            )
        )
        res = guard.handle_confirmation_reply(reply_phrase)
        assert res is not None and res.success is True, reply_phrase
        assert executed == [True], reply_phrase
