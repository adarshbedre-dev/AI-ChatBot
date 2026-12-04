import re

_DIGIT_WORDS = {
    "zero": "0",
    "oh": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "for": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}


def _spoken_words_to_digits(text: str) -> str:
    """Convert adjacent spoken digit words like 'one two three four' to '1234' for matching."""
    tokens = re.findall(r"[A-Za-z0-9]+", text.lower())
    out: list[str] = []
    digit_run: list[str] = []
    for tok in tokens:
        if tok.isdigit():
            digit_run.append(tok)
        elif tok in _DIGIT_WORDS:
            digit_run.append(_DIGIT_WORDS[tok])
        else:
            if digit_run:
                out.append("".join(digit_run))
                digit_run = []
            out.append(tok)
    if digit_run:
        out.append("".join(digit_run))
    return " ".join(out)


def check_and_mask_master_code(text: str, secret_code: str = "1234") -> tuple[bool, str]:
    """
    Detect if `secret_code` was spoken/typed (digits or spaced/spoken digit words)
    and return `(matched, masked_text)` so raw secret digits are never stored or displayed.
    """
    clean_code = re.sub(r"\D", "", (secret_code or "").strip())
    if not clean_code:
        return False, text

    raw = text.strip()
    compact_digits = re.sub(r"[\s,.-]+", "", raw)
    normalized_words = _spoken_words_to_digits(raw)

    digit_pattern = r"\s*[,.-]*\s*".join(re.escape(ch) for ch in clean_code)
    regex_digits = re.compile(rf"(?<!\d){digit_pattern}(?!\d)", re.IGNORECASE)

    reverse_words = {
        "0": "(?:0|zero|oh)",
        "1": "(?:1|one)",
        "2": "(?:2|two)",
        "3": "(?:3|three)",
        "4": "(?:4|four|for)",
        "5": "(?:5|five)",
        "6": "(?:6|six)",
        "7": "(?:7|seven)",
        "8": "(?:8|eight)",
        "9": "(?:9|nine)",
    }
    word_parts = [reverse_words.get(ch, re.escape(ch)) for ch in clean_code]
    word_sep = r"[\s,.-]+"
    regex_words = re.compile(rf"\b{word_sep.join(word_parts)}\b", re.IGNORECASE)

    matched = bool(
        regex_digits.search(raw)
        or regex_words.search(raw)
        or re.search(rf"\b{re.escape(clean_code)}\b", normalized_words)
        or re.fullmatch(re.escape(clean_code), compact_digits)
    )
    if not matched:
        return False, text

    masked = regex_digits.sub("[verified]", raw)
    masked = regex_words.sub("[verified]", masked)
    masked = " ".join(masked.split())
    return True, masked


_TERMINATE_PATTERNS = (
    re.compile(
        r"\b(?:terminate|exit|leave|end|stop|disable|deactivate|turn off|switch off|shut off|cancel|quit|revoke|lock)\s+(?:the\s+)?master(?:\s+(?:mode|access|session))?\b"
    ),
    re.compile(r"\bswitch(?:\s+back)?\s+to\s+(?:guest|normal)(?:\s+mode)?\b"),
    re.compile(r"\b(?:enter|enable|go\s+back\s+to|return\s+to)\s+(?:guest|normal)\s+mode\b"),
    re.compile(r"\block\s+(?:yourself|pippo|assistant|apps)(?:\s+again)?\b"),
)
_NEGATED_PREFIX = re.compile(r"\b(?:don'?t|do not|never|not)\s+$")


def is_terminate_master_command(text: str) -> bool:
    """Return True when the speaker asks to end Master mode and return to Guest mode."""
    normalized = re.sub(r"[^a-z0-9']+", " ", (text or "").lower()).strip()
    if not normalized:
        return False
    for pattern in _TERMINATE_PATTERNS:
        match = pattern.search(normalized)
        if match:
            prefix = normalized[: match.start()]
            if _NEGATED_PREFIX.search(prefix):
                continue
            return True
    return False


_ENABLE_MASTER_PATTERNS = (
    re.compile(
        r"\b(?:turn\s+on|switch\s+on|switch\s+to|enable|activate|enter|start|open|unlock|verify|give\s+me|go\s+to|put\s+on|set)\s+(?:the\s+)?master(?:\s+(?:mode|access|session|version))?\b"
    ),
    re.compile(r"^\s*(?:on\s+)?(?:the\s+)?master\s+mode\s*$"),
)


def is_enable_master_without_code(text: str) -> bool:
    """Return True when the user asks to turn on Master mode (used only when no secret code was given)."""
    normalized = re.sub(r"[^a-z0-9']+", " ", (text or "").lower()).strip()
    if not normalized or is_terminate_master_command(normalized):
        return False
    return any(pattern.search(normalized) for pattern in _ENABLE_MASTER_PATTERNS)


_OPEN_PERSONAS_PATTERNS = (
    re.compile(
        r"\b(?:open|show|unlock|reveal|enable|display|unhide|bring\s+up)\s+(?:the\s+)?(?:other|all|more|extra|hidden)?\s*(?:personalities|characters|personas|modes)\b"
    ),
)
_HIDE_PERSONAS_PATTERNS = (
    re.compile(
        r"\b(?:hide|close|lock|remove)\s+(?:the\s+)?(?:other|extra|all)?\s*(?:personalities|characters|personas)\b"
    ),
)


def is_open_extra_personas_command(text: str) -> bool:
    """Return True when Master Adarsh asks to reveal the hidden character modes."""
    normalized = re.sub(r"[^a-z0-9'\s]+", " ", (text or "").lower()).strip()
    if not normalized:
        return False
    return any(p.search(normalized) for p in _OPEN_PERSONAS_PATTERNS)


def is_hide_extra_personas_command(text: str) -> bool:
    """Return True when Master Adarsh asks to hide the extra character modes again."""
    normalized = re.sub(r"[^a-z0-9'\s]+", " ", (text or "").lower()).strip()
    if not normalized:
        return False
    return any(p.search(normalized) for p in _HIDE_PERSONAS_PATTERNS)
