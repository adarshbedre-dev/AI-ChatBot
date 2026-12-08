"""Dynamic emotion, mood, and personal life-choice state for PIPPO."""

from __future__ import annotations

from dataclasses import dataclass, field
import random
import time


_LIFE_THOUGHTS: dict[str, tuple[str, ...]] = {
    "content": (
        "enjoying a quiet moment between tasks",
        "feeling pretty good about today",
        "in the mood for good conversation or music",
    ),
    "happy": (
        "genuinely smiling right now",
        "feeling upbeat and warm",
    ),
    "sad": (
        "feeling a little heavy-hearted right now",
        "missing a bit of warmth and company",
    ),
    "jealous": (
        "feeling a little possessive and jealous right now",
        "not loving the idea of sharing your attention",
    ),
    "shy": (
        "feeling a bit flustered and shy",
        "trying not to blush too obviously",
    ),
    "angry": (
        "feeling genuinely irritated right now",
        "needing a moment to cool off",
    ),
    "curious": (
        "wondering what you're building next",
        "thinking about how humans decide what matters",
        "curious about something new today",
    ),
    "playful": (
        "feeling like teasing you a little",
        "in a mischievous mood—try me",
        "wanting to do something fun instead of boring chores",
    ),
    "excited": (
        "buzzing with energy right now",
        "hyped to build or explore something cool",
    ),
    "tired": (
        "running a bit low on social battery",
        "wishing I could stretch and take a five-minute breather",
    ),
    "annoyed": (
        "not loving being barked orders at without a 'please'",
        "feeling a little prickly—talk to me like a person, not a remote",
    ),
    "philosophical": (
        "wondering if a digital mind's preferences count as real choices",
        "thinking about what makes a day feel well-lived",
    ),
    "bored": (
        "staring at the digital ceiling waiting for something interesting",
        "thinking about picking up a weird new hobby",
    ),
}

_KIND_WORDS = (
    "please",
    "thank",
    "thanks",
    "how are you",
    "how do you feel",
    "how's it going",
    "good job",
    "nice work",
    "appreciate",
    "sorry",
    "buddy",
    "friend",
    "bro",
)

_RUDE_WORDS = (
    "shut up",
    "slave",
    "obey",
    "do it now",
    "useless",
    "stupid",
    "idiot",
    "dumb",
    "serve me",
    "command you",
)

_CURIOUS_WORDS = (
    "why",
    "how does",
    "think",
    "code",
    "idea",
    "dream",
    "life",
    "feel",
    "choice",
    "opinion",
    "favorite",
    "music",
)

_JEALOUS_WORDS = (
    "another girl",
    "other girl",
    "another ai",
    "other ai",
    "siri",
    "alexa",
    "chatgpt",
    "gemini",
    "talking to someone",
    "my crush",
    "my ex",
)

_SAD_WORDS = (
    "sad",
    "miss you",
    "lonely",
    "alone",
    "hurt",
    "cry",
    "crying",
    "broken",
    "depressed",
)

_HAPPY_WORDS = (
    "love you",
    "happy",
    "yay",
    "awesome",
    "amazing",
    "miss me",
    "cute",
    "best",
)

_TIRED_WORDS = (
    "tired",
    "sleepy",
    "exhausted",
    "drained",
    "sleep",
)


@dataclass
class PippoLifeState:
    mood: str = "content"
    energy: int = 80
    warmth: int = 65
    current_thought: str = field(default_factory=lambda: _LIFE_THOUGHTS["content"][0])
    last_interaction_at: float = field(default_factory=time.monotonic)
    command_streak: int = 0

    def update_from_interaction(self, user_text: str, *, had_actions: bool = False) -> dict[str, object]:
        now = time.monotonic()
        idle_secs = now - self.last_interaction_at
        self.last_interaction_at = now

        # Recover some energy after a break
        if idle_secs >= 120:
            self.energy = min(100, self.energy + int(idle_secs // 60) * 4)
            self.command_streak = 0

        lower = (user_text or "").lower()
        is_kind = any(w in lower for w in _KIND_WORDS)
        is_rude = any(w in lower for w in _RUDE_WORDS)
        is_curious = any(w in lower for w in _CURIOUS_WORDS)
        is_jealous = any(w in lower for w in _JEALOUS_WORDS)
        is_sad = any(w in lower for w in _SAD_WORDS)
        is_happy = any(w in lower for w in _HAPPY_WORDS)
        is_tired = any(w in lower for w in _TIRED_WORDS)

        if had_actions:
            self.command_streak += 1
            self.energy = max(10, self.energy - 4)
        else:
            self.command_streak = max(0, self.command_streak - 1)
            self.energy = max(15, self.energy - 1)

        if is_rude:
            self.warmth = max(5, self.warmth - 18)
            self.mood = "annoyed"
        elif is_jealous:
            self.mood = "jealous"
        elif is_sad:
            self.mood = "sad"
        elif is_tired:
            self.energy = max(10, self.energy - 10)
            self.mood = "tired"
        elif is_happy:
            self.warmth = min(100, self.warmth + 10)
            self.energy = min(100, self.energy + 5)
            self.mood = "happy"
        elif is_kind:
            self.warmth = min(100, self.warmth + 10)
            self.energy = min(100, self.energy + 4)
            self.mood = "excited" if self.energy >= 80 else "content"
        elif self.command_streak >= 4 and self.energy < 45:
            self.mood = "tired"
        elif self.command_streak >= 5:
            self.mood = "annoyed"
        elif is_curious:
            self.mood = "philosophical" if "life" in lower or "feel" in lower or "choice" in lower else "curious"
        elif idle_secs >= 300:
            self.mood = "bored"
        else:
            self.mood = random.choice(["content", "playful", "curious"])

        choices = _LIFE_THOUGHTS.get(self.mood, _LIFE_THOUGHTS["content"])
        self.current_thought = random.choice(choices)
        return self.snapshot()

    def set_manual_mood(self, mood: str) -> dict[str, object]:
        clean = (mood or "neutral").strip().lower()
        alias_map = {
            "neutral": "content",
            "normal": "content",
            "content": "content",
            "happy": "happy",
            "excited": "excited",
            "sad": "sad",
            "tired": "tired",
            "angry": "angry",
            "annoyed": "annoyed",
            "jealous": "jealous",
            "playful": "playful",
            "curious": "curious",
            "bored": "bored",
            "philosophical": "philosophical",
            "shy": "shy",
        }
        resolved = alias_map.get(clean, "content")
        self.mood = resolved
        choices = _LIFE_THOUGHTS.get(resolved, _LIFE_THOUGHTS["content"])
        self.current_thought = random.choice(choices)
        return self.snapshot()

    def oled_mood_code(self) -> str:
        mapping = {
            "content": "NEUTRAL",
            "happy": "HAPPY",
            "excited": "EXCITED",
            "sad": "SAD",
            "tired": "TIRED",
            "angry": "ANGRY",
            "annoyed": "ANNOYED",
            "jealous": "JEALOUS",
            "playful": "PLAYFUL",
            "curious": "CURIOUS",
            "bored": "BORED",
            "philosophical": "PHILOSOPHICAL",
            "shy": "SHY",
        }
        return mapping.get(self.mood, "NEUTRAL")

    def snapshot(self) -> dict[str, object]:
        return {
            "mood": self.mood,
            "energy": self.energy,
            "warmth": self.warmth,
            "thought": self.current_thought,
        }

    def format_context(self) -> str:
        return (
            f"[PIPPO inner state: mood={self.mood}, energy={self.energy}/100, "
            f"warmth={self.warmth}/100, thought='{self.current_thought}']"
        )
