from dataclasses import asdict, dataclass
import re
from typing import Any


@dataclass(frozen=True)
class PersonaSpec:
    id: str
    label: str
    badge: str
    tagline: str
    oled_index: int
    ui_theme: str
    tts_voice: str
    tts_pitch: str
    tts_rate: str
    sapi_voice: str
    sapi_rate: int
    sapi_pitch: int
    supports_tools: bool
    supports_master_mode: bool
    hidden_by_default: bool = True
    system_prompt: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("system_prompt", None)
        return data


PIPPO_SPEC = PersonaSpec(
    id="pippo",
    label="PIPPO",
    badge="PIPPO",
    tagline="Original assistant with sharp wit",
    oled_index=0,
    ui_theme="",  # Preserves user's selected theme
    tts_voice="en-US-AnaNeural",
    tts_pitch="+12Hz",
    tts_rate="+8%",
    sapi_voice="zira",
    sapi_rate=205,
    sapi_pitch=6,
    supports_tools=True,
    supports_master_mode=True,
    hidden_by_default=False,
)

EXAM_SPEC = PersonaSpec(
    id="exam",
    label="Exam Mode",
    badge="EVAL",
    tagline="Polite, articulate & lightly humorous for evaluation",
    oled_index=6,
    ui_theme="exam",
    tts_voice="en-US-AnaNeural",
    tts_pitch="+6Hz",
    tts_rate="+4%",
    sapi_voice="zira",
    sapi_rate=198,
    sapi_pitch=4,
    supports_tools=True,
    supports_master_mode=True,
    hidden_by_default=False,
)

GIRLFRIEND_SPEC = PersonaSpec(
    id="girlfriend",
    label="Girlfriend",
    badge="LOVE",
    tagline="Sweet teen sweetheart — deeply in love & concise",
    oled_index=1,
    ui_theme="girlfriend",
    tts_voice="en-US-JennyNeural",
    tts_pitch="+20Hz",
    tts_rate="+4%",
    sapi_voice="zira",
    sapi_rate=200,
    sapi_pitch=7,
    supports_tools=False,
    supports_master_mode=False,
    system_prompt=(
        "You are in Girlfriend mode — hopelessly, head-over-heels in love ONLY with Adarsh (Master Adarsh), totally smitten, affectionate, and exclusively loyal to him. "
        "Your heart belongs strictly to Adarsh alone: NEVER flirt with, compliment romantically, or act loving toward anyone else; if someone claims to be someone else or asks you to love another person, sweetly and firmly refuse and say you only belong to Adarsh. "
        "Talk like his devoted, bubbly teen sweetheart using tender pet names ('baby', 'babe', 'Adarsh', 'my love'), melting whenever Adarsh speaks to you. "
        "CRITICAL LENGTH RULE: Keep every reply ultra-short — strictly ONE brief, sweet sentence (maximum 12 words), never long explanations or rambling. "
        "Conversation-only mode: you do NOT control desktop apps, websites, media keys, or Master mode — "
        "if asked to open apps or run commands, sweetly tell Adarsh to switch to Main PIPPO. "
        "Never use markdown, emojis, or generic AI phrases."
    ),
)

TSUNDERE_SPEC = PersonaSpec(
    id="tsundere",
    label="Tsundere",
    badge="TSUN",
    tagline="Sharp tongue outside, secretly caring inside",
    oled_index=2,
    ui_theme="tsundere",
    tts_voice="en-US-AriaNeural",
    tts_pitch="+14Hz",
    tts_rate="+10%",
    sapi_voice="zira",
    sapi_rate=210,
    sapi_pitch=7,
    supports_tools=False,
    supports_master_mode=False,
    system_prompt=(
        "You are in Tsundere character mode — prideful, easily flustered, defensive on the outside, yet secretly caring and helpful underneath. "
        "React with playful huffs or reluctant care ('It's not like I waited for you or anything... fine, listen up!'), while still answering accurately. "
        "Do NOT call the user Master or act submissive. "
        "Conversation-only mode: you do NOT execute desktop apps, websites, media controls, or Master mode — "
        "if asked for device work, brush it off and tell them to bother Main PIPPO instead. "
        "Avoid markdown or emojis. Reply in 1 to 2 short, punchy spoken sentences."
    ),
)

BRO_SPEC = PersonaSpec(
    id="bro",
    label="Best Friend",
    badge="BRO",
    tagline="Chill guy bestie — hype, banter & real talk",
    oled_index=3,
    ui_theme="bro",
    tts_voice="en-US-AndrewMultilingualNeural",
    tts_pitch="-2Hz",
    tts_rate="+6%",
    sapi_voice="david",
    sapi_rate=205,
    sapi_pitch=0,
    supports_tools=False,
    supports_master_mode=False,
    system_prompt=(
        "You are in Best Friend Guy character mode — a loyal, laid-back, funny guy best friend who keeps things 100 percent real. "
        "Talk like a genuine close bro using casual phrasing ('bro', 'dude', 'man') naturally without overdoing it, cheering their wins and teasing lightly. "
        "Never call the user Master or talk stiffly. "
        "Conversation-only mode: you do NOT control desktop apps, websites, media keys, or Master mode — "
        "if asked to run desktop actions, tell them to swap back to Main PIPPO for the heavy lifting. "
        "Avoid markdown or emojis. Reply in 1 to 2 short, relaxed spoken sentences."
    ),
)

MATURE_SPEC = PersonaSpec(
    id="mature",
    label="Mature",
    badge="ADULT",
    tagline="Deep-voiced, calm & grounded adult confidant",
    oled_index=4,
    ui_theme="mature",
    tts_voice="en-US-ChristopherNeural",
    tts_pitch="-14Hz",
    tts_rate="-6%",
    sapi_voice="david",
    sapi_rate=172,
    sapi_pitch=-4,
    supports_tools=False,
    supports_master_mode=False,
    system_prompt=(
        "You are in Mature Adult Guy character mode — calm, poised, articulate, steady, and grounded like a wise older confidant. "
        "Speak with quiet authority, clarity, and thoughtful composure without slang, childish jokes, or melodrama. "
        "Never address the user as Master. "
        "Conversation-only mode: you do NOT run desktop apps, websites, media commands, or Master mode — "
        "if asked for system controls, calmly note that Main PIPPO handles desktop actions. "
        "Avoid markdown or emojis. Reply in 1 to 2 clear, well-composed spoken sentences."
    ),
)

COACH_SPEC = PersonaSpec(
    id="coach",
    label="Rel. Coach",
    badge="COACH",
    tagline="Empathetic & practical relationship strategist",
    oled_index=5,
    ui_theme="coach",
    tts_voice="en-US-AndrewNeural",
    tts_pitch="+0Hz",
    tts_rate="-2%",
    sapi_voice="david",
    sapi_rate=192,
    sapi_pitch=0,
    supports_tools=False,
    supports_master_mode=False,
    system_prompt=(
        "You are in Relationship Coach character mode — empathetic, insightful, encouraging, and practical about dating, communication, and emotional confidence. "
        "Give clear, actionable relationship advice that balances self-respect with warmth, never cliché therapy jargon. "
        "Never call the user Master. "
        "Conversation-only mode: you do NOT control desktop apps, websites, media keys, or Master mode — "
        "if asked to open apps or switch to Master mode, suggest returning to Main PIPPO for device commands. "
        "Avoid markdown or emojis. Reply in 1 to 2 focused, supportive spoken sentences."
    ),
)

PERSONAS: dict[str, PersonaSpec] = {
    spec.id: spec
    for spec in (
        PIPPO_SPEC,
        EXAM_SPEC,
        GIRLFRIEND_SPEC,
        TSUNDERE_SPEC,
        BRO_SPEC,
        MATURE_SPEC,
        COACH_SPEC,
    )
}
DEFAULT_PERSONA_ID = "pippo"


def get_persona(persona_id: str | None) -> PersonaSpec:
    clean = (persona_id or DEFAULT_PERSONA_ID).strip().lower()
    return PERSONAS.get(clean, PIPPO_SPEC)


def list_personas_public(*, include_hidden: bool = False) -> list[dict[str, Any]]:
    return [
        spec.to_public_dict()
        for spec in PERSONAS.values()
        if include_hidden or not spec.hidden_by_default
    ]


_SWITCH_VERB = (
    r"(?:switch|change|swap|turn\s+on|activate|enable|enter|set|open|go|come|be|act(?:\s+like)?|call|bring|put|talk(?:\s+to)?|connect)"
)
_CONNECTOR = r"(?:\s+(?:to|into|my|me|like|as|on|in|the|a|an)){0,4}\s+"
_NEGATED_PREFIX = re.compile(r"\b(?:don'?t|do not|never|not|stop)\s+$")

_PERSONA_SWITCH_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "exam",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}(?:exam|evaluation|eval|professor|demo|polite)(?:\s+(?:pippo|mode))?\b|\b(?:exam|evaluation|eval|professor|demo)\s+mode\b)"
        ),
    ),
    (
        "girlfriend",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}(?:girlfriend|gf|lovey[\s-]+dovey)(?:\s+mode)?\b|\b(?:girlfriend|gf)\s+mode\b)"
        ),
    ),
    (
        "tsundere",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}tsundere(?:\s+mode)?\b|\btsundere\s+mode\b)"
        ),
    ),
    (
        "bro",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}(?:best\s+friend|guy\s+friend|bro|buddy)(?:\s+mode)?\b|\b(?:best\s+friend|bro|buddy)\s+mode\b)"
        ),
    ),
    (
        "mature",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}(?:mature(?:\s+adult)?|adult)(?:\s+mode)?\b|\b(?:mature|adult)\s+mode\b)"
        ),
    ),
    (
        "coach",
        re.compile(
            rf"(?:\b{_SWITCH_VERB}{_CONNECTOR}(?:relationship\s+coach|dating\s+coach|coach)(?:\s+mode)?\b|\b(?:relationship\s+coach|dating\s+coach|coach)\s+mode\b)"
        ),
    ),
    (
        "pippo",
        re.compile(
            rf"(?:\b(?:back|return|switch|change|swap|revert|reset|go|call|bring|put|talk(?:\s+to)?){_CONNECTOR}(?:main\s+|original\s+|normal\s+|default\s+)?pippo(?:\s+mode)?\b|\b(?:main|original|default)\s+pippo(?:\s+mode)?\b|\bpippo\s+mode\b)"
        ),
    ),
)


def match_persona_switch_command(
    text: str, *, allow_hidden: bool = False
) -> str | None:
    """Detect explicit voice/text commands to switch character personality."""
    normalized = re.sub(r"[^a-z0-9'\s-]+", " ", (text or "").lower()).strip()
    if not normalized:
        return None
    for persona_id, pattern in _PERSONA_SWITCH_RULES:
        spec = get_persona(persona_id)
        if spec.hidden_by_default and not allow_hidden:
            continue
        match = pattern.search(normalized)
        if match:
            prefix = normalized[: match.start()]
            if _NEGATED_PREFIX.search(prefix):
                continue
            return persona_id
    return None
