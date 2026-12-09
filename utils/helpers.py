"""Shared text normalization, wake-word stripping, and Telugu/Tenglish command helpers."""

from __future__ import annotations

import re

_WAKE_NAMES = r"(?:jarvis|jervis|jarves|jarwis|tejaavis|sejavis|arvees|service|జార్విస్)"
_QUESTION_GUARD_RE = re.compile(
    r"^(?:what|why|how|when|where|who|which|explain|describe|write\s+code|summarize)\b",
    re.IGNORECASE,
)
_ACTION_TAIL_RE = re.compile(
    r"\b("
    r"(?:open|launch|start|close|exit|quit)\s+(?:(?:the|this|that)\s+)?(?:youtube|google|github|chrome|whatsapp|whatapp|what's\s+up|whats\s+up|whatsup|whats\s+app|what\s+app|notepad|calculator|paint|painting|paintings|binding|pending|edge|vs\s*code|file\s+explorer|task\s+manager|settings|incognito|app|application|program|window|browser|it|that)\b.*"
    r"|(?:draw|sketch|paint)\s+.+"
    r"|(?:scroll(?:\s+(?:up|down|to\s+(?:the\s+)?(?:top|bottom)))?|go\s*(?:up|down)|godowm|page\s+(?:up|down)|move\s+(?:up|down))\b.*"
    r"|(?:cut|end|n|stop|disconnect|cancel|reject|decline|close)\s+(?:(?:the|this|that|my|active)\s+)?(?:whatsapp\s+)?(?:voice\s+|video\s+)?call\b.*"
    r"|hang\s*up(?:\s+(?:(?:the|this|that|my|active)\s+)?(?:whatsapp\s+)?call)?\b.*"
    r"|(?:shut\s*down|shutdown|restart|re-?start|reboot|power\s+off|(?:turn|switch)\s+off)(?:\s+(?:the|my)?\s*(?:pc|computer|laptop|system|windows))?\b.*"
    r"|(?:thank\s*you|thanks|thankyou|dhanyavadalu)\b.*"
    r"|(?:search|google|youtube)\s+(?:for\s+)?.+"
    r")$",
    re.IGNORECASE,
)
_LEADING_FILLER_RE = re.compile(
    r"^(?:so|well|um+|uh+|ah+|now|and|hey|hi|hello|ok|okay|yo|just|please|kindly|"
    r"i\s+told\s+you\s+to|i\s+asked\s+you\s+to|i\s+want\s+you\s+to|go\s+ahead\s+and|"
    r"can\s+you|could\s+you|would\s+you|will\s+you|tell\s+me|"
    r"హే|హలో|ఓకే|దయచేసి)\b[\s,.:;!?-]*",
    re.IGNORECASE,
)
_WAKE_PREFIX_RE = re.compile(
    rf"^(?:(?:(?:is|his|this|it'?s|its|as|yes|say)\s+)?{_WAKE_NAMES})\b[\s,.:;!?-]*",
    re.IGNORECASE,
)
_WAKE_SUFFIX_RE = re.compile(
    rf"[\s,.:;!?-]*\b{_WAKE_NAMES}$",
    re.IGNORECASE,
)
_POLITE_SUFFIX_RE = re.compile(
    r"[\s,]*(?:please|for me|right now|now)$",
    re.IGNORECASE,
)

# Canonical replacements from Telugu script / Romanized Tenglish terms to English equivalents
_TELUGU_TERM_MAP = (
    ("నోట్‌ప్యాడ్", "notepad"),
    ("నోట్ ప్యాడ్", "notepad"),
    ("నోట్పాడ్", "notepad"),
    ("క్యాలిక్యులేటర్", "calculator"),
    ("యూట్యూబ్", "youtube"),
    ("గూగుల్", "google"),
    ("క్రోమ్", "chrome"),
    ("వాట్సాప్", "whatsapp"),
    ("వాట్సప్", "whatsapp"),
    ("సెట్టింగ్స్", "settings"),
    ("ఫైల్ ఎక్స్‌ప్లోరర్", "file explorer"),
    ("ఫైల్ ఎక్స్ప్లోరర్", "file explorer"),
    ("టాస్క్ మేనేజర్", "task manager"),
    ("గీతమ్", "github"),
    ("గిట్‌హబ్", "github"),
    ("ఓపెన్ చెయ్యి", "open"),
    ("ఓపెన్ చేయి", "open"),
    ("ఓపెన్ చేయ్", "open"),
    ("ఓపెన్", "open"),
    ("తెరువు", "open"),
    ("తెరవండి", "open"),
    ("సెర్చ్ చెయ్యి", "search"),
    ("సెర్చ్ చేయి", "search"),
    ("సెర్చ్", "search"),
    ("వెతుకు", "search"),
    ("టైం", "time"),
    ("సమయం", "time"),
    ("తేదీ", "date"),
    ("బ్యాటరీ", "battery"),
    ("వాల్యూమ్", "volume"),
    ("పెంచు", "increase"),
    ("తగ్గించు", "decrease"),
    ("మ్యూట్", "mute"),
    ("పంపు", "send"),
    ("పంపించు", "send"),
    ("లో", "in"),
    ("కి", "to"),
    ("అవును", "yes"),
    ("సరే", "yes"),
    ("వద్దు", "cancel"),
    ("ఆపు", "cancel"),
)


def strip_wake_and_fillers(text: str, keep_punctuation: bool = False) -> str:
    """Remove wake-word phrases and conversational wrappers from the start/end of text."""
    if keep_punctuation:
        cleaned = " ".join(text.strip().split())
        cleaned = re.sub(r"[.,!?;:]+$", "", cleaned).strip()
    else:
        cleaned = re.sub(r"[^\w\s./:-\u0C00-\u0C7F]", " ", text.lower())
        cleaned = re.sub(r"[.,!?;:]+(?=\s|$)", " ", cleaned)
        cleaned = " ".join(cleaned.split())

    while True:
        updated = _WAKE_PREFIX_RE.sub("", cleaned).strip()
        updated = _LEADING_FILLER_RE.sub("", updated).strip()
        updated = _WAKE_SUFFIX_RE.sub("", updated).strip()
        updated = _POLITE_SUFFIX_RE.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated

    # Recover command when Google/Whisper mishears 'Hey Jarvis' as 1-4 non-question words before an action
    if not _QUESTION_GUARD_RE.search(cleaned):
        # Find the last explicit action match (e.g. "Hisar which close WhatsApp" -> "close WhatsApp")
        matches = list(
            re.finditer(
                r"\b(?:(?:open|launch|start|close|exit|quit)\s+(?:(?:the|this|that)\s+)?(?:youtube|google|github|chrome|whatsapp|whatapp|what's\s+up|whats\s+up|whatsup|whats\s+app|what\s+app|notepad|calculator|paint|painting|paintings|binding|pending|edge|vs\s*code|file\s+explorer|task\s+manager|settings|incognito|app|application|program|window|browser|it|that)"
                r"|(?:draw|sketch|paint|drop)\s+(?:a|an|some|the)?\s*\w+"
                r"|(?:scroll(?:\s+(?:up|down|to\s+(?:the\s+)?(?:top|bottom)))?|go\s*(?:up|down)|godowm|page\s+(?:up|down)|move\s+(?:up|down))"
                r"|(?:cut|end|n|stop|disconnect|cancel|reject|decline|close)\s+(?:(?:the|this|that|my|active)\s+)?(?:whatsapp\s+)?(?:voice\s+|video\s+)?call"
                r"|hang\s*up"
                r"|(?:shut\s*down|shutdown|restart|re-?start|reboot|power\s+off|(?:turn|switch)\s+off)(?:\s+(?:the|my)?\s*(?:pc|computer|laptop|system|windows))?"
                r"|(?:thank\s*you|thanks|thankyou|dhanyavadalu))\b",
                cleaned,
                re.IGNORECASE,
            )
        )
        if matches and matches[-1].start() > 0:
            prefix_words = cleaned[: matches[-1].start()].strip().split()
            if len(prefix_words) <= 5 and not any(w.lower() in ("and", "then") for w in prefix_words[-1:]):
                cleaned = cleaned[matches[-1].start() :].strip()
        elif not re.match(r"^(?:open|launch|start|close|exit|quit|draw|sketch|paint|scroll|go|goup|godown|godowm|page|move|cut|end|hang|shut|shutdown|restart|reboot|power|turn|switch|search|send|check|what|volume|mute|unmute|lock|thank|thanks)\b", cleaned, re.IGNORECASE):
            tail_m = _ACTION_TAIL_RE.search(cleaned)
            if tail_m and len(cleaned[: tail_m.start()].split()) <= 4:
                cleaned = tail_m.group(1).strip()

    return cleaned


_GRATITUDE_RE = re.compile(
    r"(?:^(?:thank\s*you|thankyou|thanks|thx|ty|many\s+thanks|dhanyavadalu|ధన్యవాదాలు|థాంక్స్)\b"
    r"|\b(?:thank\s*you|thankyou|thanks(?:\s+(?:a\s+lot|so\s+much|very\s+much))?|i\s+appreciate\s+(?:it|that)|appreciate\s+it|dhanyavadalu)$)",
    re.IGNORECASE,
)
_COMMAND_VERB_RE = re.compile(
    r"\b(?:open|launch|start|close|exit|quit|search|google|youtube|send|message|call|restart|shutdown|shut\s+down|reboot|check|set|lock)\b",
    re.IGNORECASE,
)


def is_thank_you_phrase(text: str) -> bool:
    """Return True if text (after wake-word/punctuation cleanup) expresses gratitude."""
    cleaned = strip_wake_and_fillers(text)
    if not cleaned or _COMMAND_VERB_RE.search(cleaned):
        return False
    return bool(len(cleaned.split()) <= 10 and _GRATITUDE_RE.search(cleaned))


def format_gentle_thank_you_reply(user_name: str = "") -> str:
    """Return a warm, gentle reply acknowledging gratitude, using user_name if known."""
    name = user_name.strip()
    if name:
        return f"You're most welcome, {name}. It's always a pleasure to help you, anytime."
    return "You're most welcome. It's always a pleasure to help you, anytime."


def normalize_stt_conjunctions(text: str) -> str:
    """Fix frequent STT conjunction mishearings like 'ans' -> 'and'."""
    return re.sub(r"\bans\b", "and", text, flags=re.IGNORECASE)


def normalize_telugu_and_tenglish(text: str) -> str:
    """Translate common Telugu script and Romanized Tenglish command phrases into canonical English."""
    working = strip_wake_and_fillers(text, keep_punctuation=True)
    if not working:
        return working

    for src, dst in _TELUGU_TERM_MAP:
        working = working.replace(src, f" {dst} ")
    working = " ".join(working.split())
    # Remove stray commas between app name and verb ("WhatsApp, OpenChile" -> "whatsapp openchile")
    lowered = re.sub(r"[,]+", " ", working.lower())
    lowered = " ".join(lowered.split())

    # Tenglish system commands
    tenglish_direct = (
        (r"^(?:ippudu\s+)?time\s+(?:entha|enti|ayindi|cheppu)$", "what time is it"),
        (r"^(?:ee\s*roju\s+|eroju\s+|today\s+)?date\s+(?:entha|enti|cheppu)$", "what is the date"),
        (r"^battery\s+(?:entha|enti|undi|status|cheppu).*$", "check battery"),
        (r"^(?:volume|sound)\s+(?:penchu|ekkuva\s+chey(?:yi)?)$", "volume up"),
        (r"^(?:volume|sound)\s+(?:tagginchu|takkuva\s+chey(?:yi)?)$", "volume down"),
        (r"^mute\s+(?:chey(?:yi|andi)?|pettu)$", "mute"),
        (r"^unmute\s+(?:chey(?:yi|andi)?)$", "unmute"),
        (r"^(?:increase|volume\s+increase)$", "volume up"),
        (r"^(?:decrease|volume\s+decrease)$", "volume down"),
    )
    for pat, replacement in tenglish_direct:
        if re.match(pat, lowered):
            return replacement

    # Tenglish confirmations
    if lowered in ("avunu", "ha", "haa", "sare", "ok sare", "chey", "cheyyi"):
        return "yes"
    if lowered in ("vaddu", "oddu", "aapu", "apu"):
        return "cancel"

    # Tenglish/mixed WhatsApp end call: "call cut cheyyi" / "whatsapp call cut cheyyi"
    if re.match(r"^(?:whatsapp\s+)?call\s+(?:cut|end|stop|aapu|cancel)(?:\s+chey(?:yi|i|andi)?)?$", lowered):
        return "end whatsapp call"

    # Tenglish/mixed WhatsApp call: "madhav ki whatsapp lo call cheyyi" / "madhav ki call cheyyi"
    call_patterns = (
        r"^(.+?)\s+(?:ki|ku)\s+whatsapp\s+(?:lo|in)\s+(video\s+)?call(?:\s+chey(?:yi|i)?)?$",
        r"^whatsapp\s+(?:lo|in)\s+(.+?)\s+(?:ki|ku)\s+(video\s+)?call(?:\s+chey(?:yi|i)?)?$",
        r"^(.+?)\s+(?:ki|ku)\s+(video\s+)?call\s+chey(?:yi|i|andi)?$",
    )
    for pat in call_patterns:
        mc = re.match(pat, lowered)
        if mc:
            contact = mc.group(1).strip()
            call_kind = "video call" if mc.group(2) else "call"
            if contact:
                return f"{call_kind} {contact} on whatsapp"

    # Tenglish/mixed WhatsApp send: "praveen ki whatsapp lo hi pampu" / "whatsapp lo praveen ki hi send cheyyi"
    wa_patterns = (
        r"^(.+?)\s+(?:ki|ku)\s+whatsapp\s+(?:lo|in)\s+(.+?)\s+(?:send|pampu|pampinchu)(?:\s+chey(?:yi|i)?)?$",
        r"^whatsapp\s+(?:lo|in)\s+(.+?)\s+(?:ki|ku)\s+(.+?)\s+(?:send|pampu|pampinchu)(?:\s+chey(?:yi|i)?)?$",
        r"^(.+?)\s+(?:ki|ku)\s+(.+?)\s+(?:send\s+chey(?:yi|i)?|pampu|pampinchu)$",
    )
    for pat in wa_patterns:
        m = re.match(pat, lowered)
        if m:
            contact = m.group(1).strip()
            msg = m.group(2).strip()
            if contact and msg:
                return f"send {msg} to {contact} on whatsapp"

    # Tenglish verb-last open: "<target> open cheyyi/chey/teeyu/teruvu" (+ common Whisper phonetic variants)
    m_open = re.match(
        r"^(.+?)\s+(?:open\s+(?:chey(?:yi|i|andi)?|pettu|chile|jay|chei|chai|che)|obanchei|teruvu|teeyu|open)$",
        lowered,
    )
    if m_open:
        target = m_open.group(1).strip()
        if target and not target.startswith(("open ", "launch ", "start ")):
            return f"open {target}"

    # Handle fused Whisper token like "WhatsApp OpenChile" -> "open whatsapp"
    m_fused = re.match(r"^(.+?)\s+open(?:chile|chey(?:yi|i)?|jay|chei)$", lowered)
    if m_fused:
        target = m_fused.group(1).strip()
        if target:
            return f"open {target}"

    # Tenglish verb-last close: "<target> close cheyyi/bandh cheyyi/aapu" -> "close <target>"
    m_close = re.match(
        r"^(.+?)\s+(?:close\s+(?:chey(?:yi|i|andi)?|pettu|chile|jay|chei)|bandh?\s+chey(?:yi|i|andi)?|close)$",
        lowered,
    )
    if m_close:
        target = m_close.group(1).strip()
        if target and not target.startswith(("close ", "exit ", "quit ")):
            return f"close {target}"

    # Tenglish verb-last search: "<site> lo <query> search cheyyi" or "<query> search cheyyi"
    m_yt = re.match(r"^youtube\s+(?:lo|in|lo\s+lo)\s+(.+?)\s+(?:search(?:\s+chey(?:yi|i)?)?|choodu|pettu)$", lowered)
    if m_yt:
        return f"search youtube for {m_yt.group(1).strip()}"

    m_search = re.match(r"^(.+?)\s+(?:search\s+chey(?:yi|i|andi)?|choodu|vetuku)$", lowered)
    if m_search:
        return f"search google for {m_search.group(1).strip()}"

    return working
