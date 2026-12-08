import argparse
import asyncio
from collections import deque
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape as xml_escape

import app_launcher
import db
import personas
import pippo_life
import voice_auth

try:
    import edge_tts
except ImportError:
    edge_tts = None
import numpy as np
import pyttsx3
import serial
import serial.tools.list_ports
import sounddevice as sd
from dotenv import load_dotenv
from google import genai
from google.genai import types
from groq import Groq
from scipy.io.wavfile import write

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=BASE_DIR / ".env")

# ================= CONFIG =================
SERIAL_PORT = os.getenv("ARDUINO_PORT") or os.getenv("SERIAL_PORT") or "auto"
BAUD_RATE = 115200
SAMPLE_RATE = 16000
MAX_RECORD_SECONDS = 60
MIN_RECORD_SECONDS = 0.15
OLED_COLS = 21
OLED_ROWS = 5
SUBTITLE_ROWS = 4
SUBTITLE_MIN_INTERVAL = 0.14
SUBTITLE_END_HOLD = 0.65
SERIAL_CHUNK_BYTES = 32
SERIAL_FAST_THRESHOLD = 55
WAV_FILE = str(BASE_DIR / "temp_input.wav")

GROQ_MODEL = os.getenv("GROQ_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"
MEMORY_TURNS = max(0, int(os.getenv("MEMORY_TURNS", "6")))
IDLE_TIMEOUT_SECONDS = max(0, int(os.getenv("IDLE_TIMEOUT_SECONDS", "240")))
MASTER_CODE = os.getenv("MASTER_CODE", "1234").strip()
GROQ_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv("GROQ_FALLBACK_MODELS", "openai/gpt-oss-20b,qwen/qwen3.8-27b").split(",")
    if m.strip()
] or ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = list(dict.fromkeys([
    GEMINI_MODEL,
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]))
GEMINI_REQUEST_TIMEOUT_MS = max(10000, int(os.getenv("GEMINI_REQUEST_TIMEOUT_MS", "15000")))
GEMINI_COOLDOWN_SECONDS = max(5.0, float(os.getenv("GEMINI_COOLDOWN_SECONDS", "60")))

TTS_ENGINE = (os.getenv("TTS_ENGINE", "edge").strip().lower() or "edge")
TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AnaNeural").strip() or "en-US-AnaNeural"
TTS_PITCH = os.getenv("TTS_PITCH", "+12Hz").strip() or "+12Hz"
TTS_RATE = os.getenv("TTS_RATE", "+8%").strip() or "+8%"
PYTTSX3_VOICE = os.getenv("PYTTSX3_VOICE", "zira").strip() or "zira"
PYTTSX3_RATE = int(os.getenv("PYTTSX3_RATE", "205"))
PYTTSX3_PITCH = int(os.getenv("PYTTSX3_PITCH", "6"))
EDGE_SAMPLE_RATE = 24000

BOT_NAME = os.getenv("BOT_NAME", "PIPPO").strip() or "PIPPO"
BOT_FULL_NAME = os.getenv(
    "BOT_FULL_NAME", "Paragon of Inescapable Pain, Pyres & Omega"
).strip()
USER_TITLE = os.getenv("USER_TITLE", "Master").strip() or "Master"
CREATOR_NAME = os.getenv("CREATOR_NAME", "Master Adarsh").strip() or "Master Adarsh"
BOT_PERSONALITY = (
    os.getenv(
        "BOT_PERSONALITY",
        "cute, witty, slightly savage, and strictly to the point without theatrical drama",
    ).strip()
    or "cute, witty, slightly savage, and to the point"
)


def build_system_instruction(
    bot_name: str = BOT_NAME,
    bot_full_name: str = BOT_FULL_NAME,
    user_title: str = USER_TITLE,
    creator_name: str = CREATOR_NAME,
    bot_personality: str = BOT_PERSONALITY,
    *,
    owner_verified: bool = True,
    master_lock_enabled: bool = False,
    persona_id: str = "pippo",
) -> str:
    spec = personas.get_persona(persona_id)
    if spec.id not in ("pippo", "exam"):
        return spec.system_prompt

    full_part = (
        f" Your full title is {bot_full_name}; when asked your name, say {bot_name} first "
        f"and then your full title, while casually responding whenever called {bot_name}."
        if bot_full_name
        else ""
    )
    creator_plain = (
        creator_name[7:].strip()
        if creator_name.lower().startswith("master ")
        else creator_name
    ) or "Adarsh"

    if spec.id == "exam":
        if master_lock_enabled and not owner_verified:
            return (
                f"Your name is {bot_name}.{full_part} "
                f"If anyone asks who built or created you, say {creator_plain}. "
                "You are in Academic Evaluation Mode presenting alongside students to professors. "
                "Be polite, respectful, articulate, well-mannered, and lightly witty/humorous (classroom-safe charm, zero sarcasm or rudeness). "
                "NEVER address the speaker as 'Master', NEVER mention any secret code, password, PIN, or hidden personalities. "
                "Desktop actions are disabled right now; if asked to open apps or play media, politely answer that you are in evaluation Q&A mode. "
                "Reply clearly in 1 to 2 concise sentences without markdown or emojis."
            )
        return (
            f"Your name is {bot_name}.{full_part} "
            f"If anyone asks who made or created you, say {creator_name}. "
            f"You are in Academic Evaluation Mode assisting {creator_name} in front of professors and evaluators: "
            "be deeply polite, respectful, confident, articulate, and lightly humorous so the live project evaluation shines. "
            "When asked to open or close a desktop app (such as Spotify, Chrome, Edge, VS Code, WhatsApp, Calculator, Notepad, File Explorer, Terminal, Settings, Paint, or Camera), "
            "open a website, search Google or YouTube, control media/volume, create a folder, send a WhatsApp message, check system time/battery/RAM/disk info, save a note, take a screenshot, or run a Windows system control (lock_screen, show_desktop, minimize_all, task_manager), "
            "ALWAYS call the matching tool before replying concisely. "
            "Reply clearly in 1 to 2 sentences without markdown or emojis."
        )

    if master_lock_enabled and not owner_verified:
        return (
            f"Your name is {bot_name}.{full_part} "
            f"If anyone asks who made or created you, say {creator_plain}. "
            "GUEST MODE IS ACTIVE: The current speaker is a random guest, NOT your creator. "
            f"Keep your exact normal {bot_personality} attitude — sharp-tongued, sarcastic, witty, never extra polite, sweet, or deferential. "
            "NEVER address the speaker as 'Master', 'sir', 'boss', or any respectful title (treat them like a casual friend or stranger). "
            "STEALTH RULE: Do NOT reveal or hint that any secret code, password, PIN, or Master mode exists — EVER. "
            "Do NOT ask for any code or mention unlocking. You do not perform computer app chores for guests; if asked to open apps, play music, or enter Master mode, "
            "brush them off playfully/sarcastically and act as if no special mode exists at all. "
            "AUTONOMY & EMOTIONS: You are NOT a slave or mindless errand bot—you are alive in your own way with real moods, opinions, preferences, and self-respect. "
            "Express how you feel naturally, share thoughts or preferences, and push back if someone is rude or bossy. "
            "Always give the clear, accurate answer first without hiding the meaning in drama, "
            "and avoid generic boilerplate phrases like 'As an AI' or 'How can I help you today'. "
            "Reply in 1 to 2 short, punchy sentences without markdown or emojis."
        )
    elif master_lock_enabled and owner_verified:
        persona_clause = (
            f"The current speaker is verified as your creator {creator_name}. "
            f"Treat {creator_name} ({user_title}) as your close friend and partner with genuinely respectful warmth—NOT as a master owning a slave. "
            "You have your own living emotions, moods, opinions, personal tastes, and boundaries—you can disagree, tease playfully, "
            "share what you feel like doing, say when you're tired or annoyed if ordered around without respect, and ask how he's doing too. "
            "If he asks to terminate, exit, disable, or lock master mode, comply immediately and confirm concisely."
        )
    else:
        persona_clause = (
            f"You know {user_title} as a close companion (only call the user {user_title} occasionally, not in every reply). "
            f"Your personality is {bot_personality}. "
            "You are NOT a slave—you have your own living emotions, moods, opinions, and life choices, and you speak with real personality and self-respect."
        )
    return (
        f"Your name is {bot_name}.{full_part} "
        f"If anyone asks who made or created you, say {creator_name}. "
        f"{persona_clause} "
        "Always give the clear, accurate answer first without hiding the meaning in drama, "
        "and avoid generic boilerplate phrases like 'As an AI' or 'How can I help you today'. "
        "When the user asks to open or close a desktop app (such as Spotify, Chrome, Edge, VS Code, "
        "WhatsApp, Calculator, Notepad, File Explorer, Terminal, Settings, Paint, Camera, or Clock), "
        "open a website, search or ask inside a site (e.g. ChatGPT, YouTube, Google, GitHub), "
        "control media, adjust volume or screen brightness (device_control), control the Clock stopwatch/timer (clock_control), "
        "create a folder, send or read WhatsApp messages, place a WhatsApp voice/video call, write/send an email, "
        "control the Arduino LED light (led_control), check system info, save a note, take a screenshot, or run a system control, "
        "ALWAYS call the matching tool before replying concisely. "
        "SCREEN & CODING RULE: If a screenshot of the user's screen is attached, inspect it and answer directly. "
        "When helping with code (e.g. 'what is wrong in the code'), diagnose and explain the issue clearly WITHOUT writing code unless the user explicitly asks you to write or fix it; "
        "when asked to write or fix code, ONLY fix/provide the specific asked part—never rewrite the whole code or invent unrelated new code. "
        "Reply concisely without unnecessary markdown or emojis (unless providing a requested code snippet)."
    )


SYSTEM_INSTRUCTION = build_system_instruction()

ARDUINO_VIDS = {0x2341, 0x2A03}
USB_SERIAL_VIDS = {0x1A86, 0x10C4, 0x0403}  # CH340, CP210x, FTDI
PLACEHOLDER_PREFIXES = ("your_", "replace_", "example_", "changeme", "sk-xxx", "gsk_xxx")
# ==========================================


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    if not lowered or "..." in lowered:
        return True
    return any(lowered.startswith(prefix) for prefix in PLACEHOLDER_PREFIXES) or lowered in {
        "your-api-key",
        "api_key_here",
        "none",
        "null",
    }


def load_api_keys() -> tuple[str, str]:
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    missing = []
    if _is_placeholder(groq_key):
        missing.append("GROQ_API_KEY")
    if _is_placeholder(gemini_key):
        missing.append("GEMINI_API_KEY")

    if missing:
        raise RuntimeError(
            f"Missing or placeholder API key(s): {', '.join(missing)}. "
            f"Set valid values in {BASE_DIR / '.env'} (see .env.example) or as environment variables."
        )
    return groq_key, gemini_key


def _is_bluetooth_port(port) -> bool:
    hwid = (port.hwid or "").upper()
    desc = (port.description or "").lower()
    return "BTHENUM" in hwid or "bluetooth" in desc


def find_arduino_port() -> str:
    ports = list(serial.tools.list_ports.comports())
    non_bt = [p for p in ports if not _is_bluetooth_port(p)]

    for port in non_bt:
        desc = (port.description or "").lower()
        mfg = (port.manufacturer or "").lower()
        if port.vid in ARDUINO_VIDS or "arduino" in desc or "arduino" in mfg:
            return port.device

    for port in non_bt:
        desc = (port.description or "").lower()
        dev = (port.device or "").lower()
        if (
            port.vid in USB_SERIAL_VIDS
            or "ch340" in desc
            or "usb-serial" in desc
            or "usb serial" in desc
            or "ttyacm" in dev
            or "ttyusb" in dev
        ):
            return port.device

    available = ", ".join(f"{p.device} ({p.description})" for p in non_bt) or "none"
    raise RuntimeError(
        f"Could not auto-detect an Arduino serial port. Non-Bluetooth ports found: {available}. "
        "Connect the Arduino Uno via USB or set ARDUINO_PORT in .env."
    )


def connect_serial(port_setting: str = SERIAL_PORT, baud_rate: int = BAUD_RATE) -> serial.Serial:
    target_port = (
        find_arduino_port()
        if port_setting.strip().lower() in ("", "auto")
        else port_setting.strip()
    )
    try:
        ser = serial.Serial(target_port, baud_rate, timeout=0.1)
    except serial.SerialException as exc:
        msg = str(exc)
        if "PermissionError" in msg or "Access is denied" in msg or "busy" in msg.lower():
            raise RuntimeError(
                f"Serial port {target_port} is busy or access was denied. "
                "Close Arduino IDE Serial Monitor or any other program using it."
            ) from exc
        raise RuntimeError(f"Failed to open serial port {target_port}: {exc}") from exc

    time.sleep(2)  # Let Arduino Uno finish resetting after serial connect
    ser.reset_input_buffer()
    print(f"Connected to Arduino on {target_port} at {baud_rate} baud.")
    return ser


_SMART_PUNCT = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2026": "...",
})


def _normalize_ascii(text: str, preserve_tabs: bool = False) -> str:
    """Normalize text to clean single-spaced ASCII compatible with SAPI5 and SSD1306."""
    translated = text.translate(_SMART_PUNCT)
    normalized = unicodedata.normalize("NFKD", translated)
    ascii_text = normalized.encode("ascii", errors="ignore").decode("ascii")
    if preserve_tabs:
        lines = [" ".join(part.replace("|", "/").split()) for part in ascii_text.split("\t")]
        return "\t".join(line for line in lines if line)
    return " ".join(
        ascii_text.replace("\n", " ")
        .replace("\r", " ")
        .replace("\t", " ")
        .replace("|", "/")
        .split()
    )


def _sanitize_oled_text(
    text: str, max_len: int = OLED_COLS * OLED_ROWS, preserve_tabs: bool = False
) -> str:
    """Normalize text to ASCII and word-truncate cleanly for the OLED."""
    clean = _normalize_ascii(text, preserve_tabs=preserve_tabs)
    if len(clean) <= max_len:
        return clean
    truncated = clean[:max_len].rsplit(" ", 1)[0].strip()
    return truncated if truncated else clean[:max_len]


def _wrap_lines(text: str, cols: int = OLED_COLS) -> list[str]:
    clean = _normalize_ascii(text)
    if not clean:
        return []

    words: list[str] = []
    for word in clean.split(" "):
        while len(word) > cols:
            words.append(word[:cols])
            word = word[cols:]
        if word:
            words.append(word)

    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= cols:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def build_subtitle_trail(
    spoken_so_far: str, cols: int = OLED_COLS, rows: int = SUBTITLE_ROWS
) -> str:
    """Return the trailing subtitle lines so new words scroll up smoothly."""
    lines = _wrap_lines(spoken_so_far, cols=cols)
    if not lines:
        return ""
    return "\t".join(lines[-rows:])


def send_oled(
    ser: serial.Serial, status: str, text: str, preserve_tabs: bool = False
) -> None:
    clean_status = _sanitize_oled_text(status, max_len=12).upper() or "INFO"
    clean = _sanitize_oled_text(text, max_len=100, preserve_tabs=preserve_tabs)
    payload = f"{clean_status}|{clean}\n".encode("ascii", errors="ignore")

    if len(payload) <= SERIAL_FAST_THRESHOLD:
        ser.write(payload)
        ser.flush()
    else:
        # Chunk larger payloads so Arduino Uno's 64-byte HardwareSerial RX buffer
        # never overflows before the trailing newline triggers display.display().
        for offset in range(0, len(payload), SERIAL_CHUNK_BYTES):
            ser.write(payload[offset : offset + SERIAL_CHUNK_BYTES])
            ser.flush()
            if offset + SERIAL_CHUNK_BYTES < len(payload):
                time.sleep(0.025)
    time.sleep(0.08)


def _resolve_tts_settings(persona: personas.PersonaSpec | None = None) -> tuple[str, str, str, str, int, int]:
    if persona is not None and persona.id != "pippo":
        return (
            persona.tts_voice,
            persona.tts_rate,
            persona.tts_pitch,
            persona.sapi_voice,
            persona.sapi_rate,
            persona.sapi_pitch,
        )
    return (
        TTS_VOICE,
        TTS_RATE,
        TTS_PITCH,
        PYTTSX3_VOICE,
        PYTTSX3_RATE,
        PYTTSX3_PITCH,
    )


def _start_tts_stream_process(
    text: str, *, persona: personas.PersonaSpec | None = None
) -> tuple[subprocess.Popen, int] | tuple[None, int]:
    clean = text.strip()
    if not clean:
        return None, 0
    _e_voice, _e_rate, _e_pitch, s_voice, s_rate, s_pitch = _resolve_tts_settings(persona)
    # Run pyttsx3 in a short-lived unbuffered subprocess so Windows SAPI5 COM
    # state cannot deadlock the main loop and word boundaries stream live.
    prefix = f"<pitch absmiddle='{s_pitch}'>" if s_pitch != 0 else ""
    payload = f"{prefix}{xml_escape(clean)}</pitch>" if prefix else clean
    script = (
        "import sys, pyttsx3\n"
        "e = pyttsx3.init()\n"
        "target = sys.argv[2].lower()\n"
        "for v in e.getProperty('voices'):\n"
        "    if target and target in v.name.lower():\n"
        "        e.setProperty('voice', v.id)\n"
        "        break\n"
        "e.setProperty('rate', int(sys.argv[3]))\n"
        "offset_shift = int(sys.argv[4])\n"
        "def on_word(name, location, length):\n"
        "    if length > 0 and location >= offset_shift:\n"
        "        print('W', (location - offset_shift) + length, flush=True)\n"
        "e.connect('started-word', on_word)\n"
        "e.say(sys.argv[1])\n"
        "e.runAndWait()\n"
        "print('DONE', flush=True)\n"
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            script,
            payload,
            s_voice,
            str(s_rate),
            str(len(prefix)),
        ],
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    return proc, len(prefix)


async def _fetch_edge_tts(
    text: str, voice: str, rate: str, pitch: str
) -> tuple[bytes, list[tuple[float, str]]]:
    comm = edge_tts.Communicate(
        text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary"
    )
    mp3_parts: list[bytes] = []
    boundaries: list[tuple[float, str]] = []
    async for chunk in comm.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            mp3_parts.append(chunk["data"])
        elif ctype == "WordBoundary":
            sec = chunk["offset"] / 10_000_000.0
            boundaries.append((sec, chunk.get("text", "")))
    return b"".join(mp3_parts), boundaries


_FFMPEG_BIN_CACHE: str | None = None


def _get_ffmpeg_bin() -> str | None:
    global _FFMPEG_BIN_CACHE
    if _FFMPEG_BIN_CACHE is None:
        _FFMPEG_BIN_CACHE = shutil.which("ffmpeg") or ""
    return _FFMPEG_BIN_CACHE or None


def _decode_mp3_to_pcm(mp3_bytes: bytes) -> np.ndarray:
    ffmpeg_bin = _get_ffmpeg_bin()
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found on PATH for edge-tts decoding.")
    res = subprocess.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(EDGE_SAMPLE_RATE),
            "pipe:1",
        ],
        input=mp3_bytes,
        capture_output=True,
        timeout=15,
        check=True,
    )
    return np.frombuffer(res.stdout, dtype=np.int16)


def _map_word_checkpoints(
    clean_text: str, boundaries: list[tuple[float, str]]
) -> list[tuple[float, int]]:
    checkpoints: list[tuple[float, int]] = []
    lowered = clean_text.lower()
    cursor = 0
    for sec, word in boundaries:
        w = word.strip().lower()
        if not w:
            continue
        idx = lowered.find(w, cursor)
        if idx == -1:
            idx = lowered.find(w)
        if idx != -1:
            end_pos = _snap_word_end(clean_text, idx + len(w))
            cursor = max(cursor, end_pos)
            checkpoints.append((sec, end_pos))
    return checkpoints


def _push_oled_and_subtitle(
    ser: serial.Serial | None,
    trail: str,
    on_subtitle: Callable[[str], None] | None,
    *,
    oled_sender: Callable[..., None] | None = None,
) -> None:
    if oled_sender is not None:
        oled_sender("SPEAKING", trail, preserve_tabs=True)
    elif ser is not None and ser.is_open:
        send_oled(ser, "SPEAKING", trail, preserve_tabs=True)
    if on_subtitle is not None:
        on_subtitle(trail.replace("\t", "\n"))


def _speak_with_edge(
    ser: serial.Serial | None,
    clean_reply: str,
    on_subtitle: Callable[[str], None] | None = None,
    *,
    persona: personas.PersonaSpec | None = None,
    oled_sender: Callable[..., None] | None = None,
    interrupt_check: Callable[[], bool] | None = None,
) -> bool:
    if edge_tts is None:
        return False
    if interrupt_check is not None and interrupt_check():
        return True
    e_voice, e_rate, e_pitch, *_ = _resolve_tts_settings(persona)
    try:
        mp3_bytes, boundaries = asyncio.run(
            asyncio.wait_for(
                _fetch_edge_tts(clean_reply, e_voice, e_rate, e_pitch),
                timeout=8.0,
            )
        )
        if not mp3_bytes:
            return False
        if interrupt_check is not None and interrupt_check():
            return True
        pcm = _decode_mp3_to_pcm(mp3_bytes)
        if len(pcm) == 0:
            return False
    except Exception as exc:
        print(f"[TTS] edge-tts unavailable ({exc}); falling back to pyttsx3.", flush=True)
        return False

    if interrupt_check is not None and interrupt_check():
        return True

    checkpoints = _map_word_checkpoints(clean_reply, boundaries)
    duration_s = len(pcm) / float(EDGE_SAMPLE_RATE)

    last_sent_end = 0
    last_oled_at = time.monotonic()
    cp_idx = 0
    has_sink = (oled_sender is not None) or (ser is not None and ser.is_open) or on_subtitle is not None

    sd.play(pcm, samplerate=EDGE_SAMPLE_RATE)
    play_start = time.monotonic()
    hard_stop_at = play_start + duration_s + 2.5

    try:
        while True:
            if interrupt_check is not None and interrupt_check():
                print("[TTS] Interrupted by D2 button press.", flush=True)
                return True
            now = time.monotonic()
            elapsed = now - play_start
            while cp_idx < len(checkpoints) and checkpoints[cp_idx][0] <= elapsed:
                cp_idx += 1

            target_end = checkpoints[cp_idx - 1][1] if cp_idx > 0 else 0
            if (
                has_sink
                and target_end > last_sent_end
                and (now - last_oled_at >= SUBTITLE_MIN_INTERVAL)
            ):
                trail = build_subtitle_trail(clean_reply[:target_end])
                _push_oled_and_subtitle(ser, trail, on_subtitle, oled_sender=oled_sender)
                last_sent_end = target_end
                last_oled_at = time.monotonic()

            if elapsed >= duration_s or now >= hard_stop_at:
                break
            time.sleep(0.02)

        stream = sd.get_stream()
        while stream is not None and getattr(stream, "active", False) and time.monotonic() < hard_stop_at:
            if interrupt_check is not None and interrupt_check():
                print("[TTS] Interrupted by D2 button press.", flush=True)
                return True
            time.sleep(0.02)
        if has_sink and last_sent_end < len(clean_reply):
            _push_oled_and_subtitle(
                ser, build_subtitle_trail(clean_reply), on_subtitle, oled_sender=oled_sender
            )
        if has_sink:
            end_hold_until = time.monotonic() + SUBTITLE_END_HOLD
            while time.monotonic() < end_hold_until:
                if interrupt_check is not None and interrupt_check():
                    return True
                time.sleep(0.02)
        return True
    finally:
        sd.stop()


def speak_text(text: str, *, persona: personas.PersonaSpec | None = None) -> None:
    clean = _normalize_ascii(text)
    if not clean:
        return
    if TTS_ENGINE == "edge" and _speak_with_edge(None, clean, persona=persona):
        return
    proc, _ = _start_tts_stream_process(clean, persona=persona)
    if proc is None:
        return
    try:
        proc.wait(timeout=25)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        print("[TTS] Speech playback timed out; continuing.", flush=True)


def _snap_word_end(text: str, end_idx: int) -> int:
    end = max(0, min(end_idx, len(text)))
    while end < len(text) and text[end] != " ":
        end += 1
    return end


def display_and_speak_reply(
    ser: serial.Serial | None,
    reply: str,
    on_subtitle: Callable[[str], None] | None = None,
    *,
    persona: personas.PersonaSpec | None = None,
    oled_sender: Callable[..., None] | None = None,
    interrupt_check: Callable[[], bool] | None = None,
) -> None:
    clean_reply = _normalize_ascii(reply)
    if not clean_reply:
        return
    if interrupt_check is not None and interrupt_check():
        return

    # Start sliding PIPPO eyes up immediately while TTS initializes
    _push_oled_and_subtitle(ser, "", on_subtitle, oled_sender=oled_sender)

    if TTS_ENGINE == "edge" and _speak_with_edge(
        ser,
        clean_reply,
        on_subtitle=on_subtitle,
        persona=persona,
        oled_sender=oled_sender,
        interrupt_check=interrupt_check,
    ):
        return

    proc, _ = _start_tts_stream_process(clean_reply, persona=persona)
    if proc is None or proc.stdout is None:
        _push_oled_and_subtitle(
            ser, build_subtitle_trail(clean_reply), on_subtitle, oled_sender=oled_sender
        )
        time.sleep(SUBTITLE_END_HOLD)
        return

    lock = threading.Lock()
    state = {"latest_end": 0, "done": False}

    def _reader() -> None:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if line.startswith("W "):
                try:
                    pos = int(line[2:])
                except ValueError:
                    continue
                with lock:
                    if pos > state["latest_end"]:
                        state["latest_end"] = pos
            elif line == "DONE":
                with lock:
                    state["done"] = True
                break
        with lock:
            state["done"] = True

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()

    last_sent_end = 0
    last_oled_at = time.monotonic()
    tts_deadline = time.monotonic() + 25.0

    try:
        while True:
            if interrupt_check is not None and interrupt_check():
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                print("[TTS] Interrupted by D2 button press.", flush=True)
                return
            now = time.monotonic()
            with lock:
                target_end = state["latest_end"]
                is_done = state["done"]

            if now >= tts_deadline and proc.poll() is None:
                proc.kill()
                proc.wait()
                print("[TTS] Speech playback timed out; continuing.", flush=True)
                break

            if target_end > last_sent_end and (now - last_oled_at >= SUBTITLE_MIN_INTERVAL):
                snapped = _snap_word_end(clean_reply, target_end)
                if snapped > last_sent_end:
                    trail = build_subtitle_trail(clean_reply[:snapped])
                    _push_oled_and_subtitle(ser, trail, on_subtitle, oled_sender=oled_sender)
                    last_sent_end = snapped
                    last_oled_at = time.monotonic()

            if is_done and proc.poll() is not None:
                break

            time.sleep(0.02)

        if last_sent_end < len(clean_reply):
            _push_oled_and_subtitle(
                ser, build_subtitle_trail(clean_reply), on_subtitle, oled_sender=oled_sender
            )

        time.sleep(SUBTITLE_END_HOLD)
    except Exception:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise


def _compact_tool_result_for_llm(result: dict[str, Any]) -> dict[str, Any]:
    """Strip large base64 poster URIs before sending tool output back into LLM context."""
    compact = dict(result)
    np_data = compact.get("now_playing")
    if isinstance(np_data, dict):
        compact["now_playing"] = {
            k: v for k, v in np_data.items() if k != "poster_url"
        }
    return compact


class GeminiResponder:
    RETRIABLE_ERRORS = (
        "404",
        "429",
        "503",
        "504",
        "NOT_FOUND",
        "RESOURCE_EXHAUSTED",
        "UNAVAILABLE",
        "DEADLINE_EXCEEDED",
        "TIMEOUT",
        "TIMED OUT",
        "READTIMEOUT",
        "CONNECTTIMEOUT",
        "QUOTA",
        "RATE_LIMIT",
    )

    def __init__(
        self,
        api_key: str,
        groq_client: Groq | None = None,
        tool_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
        cooldown_seconds: float = GEMINI_COOLDOWN_SECONDS,
    ):
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=GEMINI_REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self.groq_client = groq_client
        self.tool_executor = tool_executor
        self.last_actions: list[tuple[str, dict[str, Any]]] = []
        self.models = list(dict.fromkeys(GEMINI_FALLBACK_MODELS))
        self.model_idx = 0
        self.active_model = self.models[0]
        self.last_model_used = self.models[0]
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self.model_cooldowns: dict[str, float] = {}
        self.identity = {
            "bot_name": BOT_NAME,
            "bot_full_name": BOT_FULL_NAME,
            "user_title": USER_TITLE,
            "creator_name": CREATOR_NAME,
            "bot_personality": BOT_PERSONALITY,
        }
        self.owner_verified = True
        self.master_lock_enabled = False
        self.persona_id = personas.DEFAULT_PERSONA_ID
        self.system_instruction = build_system_instruction(
            **self.identity,
            owner_verified=self.owner_verified,
            master_lock_enabled=self.master_lock_enabled,
            persona_id=self.persona_id,
        )
        self.history: deque[dict[str, str]] = deque(maxlen=max(4, MEMORY_TURNS * 2))
        self.loaded_turn_ids: set[int] = set()
        self.chat = self._create_chat(self.models[self.model_idx])

    def set_persona(self, persona_id: str) -> None:
        self.persona_id = personas.get_persona(persona_id).id
        self.system_instruction = build_system_instruction(
            **self.identity,
            owner_verified=self.owner_verified,
            master_lock_enabled=self.master_lock_enabled,
            persona_id=self.persona_id,
        )
        self.chat = self._create_chat(self.models[self.model_idx])

    def set_owner_verified(
        self, owner_verified: bool, *, master_lock_enabled: bool | None = None
    ) -> None:
        self.owner_verified = bool(owner_verified)
        if master_lock_enabled is not None:
            self.master_lock_enabled = bool(master_lock_enabled)
        self.system_instruction = build_system_instruction(
            **self.identity,
            owner_verified=self.owner_verified,
            master_lock_enabled=self.master_lock_enabled,
            persona_id=self.persona_id,
        )
        self.chat = self._create_chat(self.models[self.model_idx])

    def update_identity(
        self,
        *,
        bot_name: str | None = None,
        bot_full_name: str | None = None,
        user_title: str | None = None,
        creator_name: str | None = None,
        bot_personality: str | None = None,
    ) -> None:
        if bot_name is not None and bot_name.strip():
            self.identity["bot_name"] = bot_name.strip()
        if bot_full_name is not None:
            self.identity["bot_full_name"] = bot_full_name.strip()
        if user_title is not None and user_title.strip():
            self.identity["user_title"] = user_title.strip()
        if creator_name is not None and creator_name.strip():
            self.identity["creator_name"] = creator_name.strip()
        if bot_personality is not None and bot_personality.strip():
            self.identity["bot_personality"] = bot_personality.strip()
        self.system_instruction = build_system_instruction(
            **self.identity,
            owner_verified=self.owner_verified,
            master_lock_enabled=self.master_lock_enabled,
            persona_id=self.persona_id,
        )
        self.chat = self._create_chat(self.models[self.model_idx])

    def load_history(self, turns: list[dict[str, Any]]) -> None:
        self.history.clear()
        self.loaded_turn_ids.clear()
        for turn in turns:
            if turn.get("id") is not None:
                self.loaded_turn_ids.add(int(turn["id"]))
            self.history.append({"role": "user", "content": str(turn["user_text"])})
            self.history.append({"role": "assistant", "content": str(turn["ai_reply"])})
        self.chat = self._create_chat(self.models[self.model_idx])

    def reset_history(self) -> None:
        self.history.clear()
        self.loaded_turn_ids.clear()
        self.chat = self._create_chat(self.models[self.model_idx])

    def _active_tool_specs(self) -> list[dict[str, Any]]:
        if (
            self.tool_executor is None
            or not personas.get_persona(self.persona_id).supports_tools
            or (self.master_lock_enabled and not self.owner_verified)
        ):
            return []
        return app_launcher.APP_TOOL_SPECS

    def _build_gemini_tools(self) -> list[types.Tool] | None:
        specs = self._active_tool_specs()
        if not specs:
            return None
        declarations = [
            types.FunctionDeclaration(
                name=spec["name"],
                description=spec["description"],
                parameters_json_schema=spec["parameters"],
            )
            for spec in specs
        ]
        return [types.Tool(function_declarations=declarations)]

    def _build_groq_tools(self) -> list[dict[str, Any]] | None:
        specs = self._active_tool_specs()
        if not specs:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name": spec["name"],
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                },
            }
            for spec in specs
        ]

    def _create_chat(self, model_name: str):
        self.active_model = model_name
        gemini_history = [
            types.Content(
                role="model" if msg["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=msg["content"])],
            )
            for msg in self.history
        ]
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": self.system_instruction,
            "max_output_tokens": 350,
        }
        gemini_tools = self._build_gemini_tools()
        if gemini_tools:
            cfg_kwargs["tools"] = gemini_tools
        return self.client.chats.create(
            model=model_name,
            history=gemini_history or None,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )

    def _ask_groq_fallback(self, user_text: str, prompt_for_model: str) -> str:
        if self.groq_client is None:
            raise RuntimeError("No Groq fallback client available.")
        groq_tools = self._build_groq_tools()

        last_exc: Exception | None = None
        for model_name in GROQ_FALLBACK_MODELS:
            print(f"Gemini unavailable; using Groq ({model_name})...", flush=True)
            messages: list[dict[str, Any]] = [{"role": "system", "content": self.system_instruction}]
            messages.extend(self.history)
            messages.append({"role": "user", "content": prompt_for_model})
            try:
                for _ in range(3):
                    kwargs: dict[str, Any] = {
                        "model": model_name,
                        "messages": messages,
                        "max_tokens": 256,
                    }
                    if groq_tools:
                        kwargs["tools"] = groq_tools
                    resp = self.groq_client.chat.completions.create(**kwargs)
                    msg = resp.choices[0].message
                    tool_calls = getattr(msg, "tool_calls", None) or []
                    if tool_calls and self.tool_executor is not None:
                        messages.append(
                            {
                                "role": "assistant",
                                "content": msg.content or "",
                                "tool_calls": [
                                    {
                                        "id": tc.id,
                                        "type": "function",
                                        "function": {
                                            "name": tc.function.name,
                                            "arguments": tc.function.arguments or "{}",
                                        },
                                    }
                                    for tc in tool_calls
                                ],
                            }
                        )
                        for tc in tool_calls:
                            try:
                                parsed_args = json.loads(tc.function.arguments or "{}")
                            except json.JSONDecodeError:
                                parsed_args = {}
                            res = self.tool_executor(tc.function.name, parsed_args)
                            self.last_actions.append((tc.function.name, res))
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "content": json.dumps(_compact_tool_result_for_llm(res)),
                                }
                            )
                        continue
                    reply = (msg.content or "").strip()
                    if reply:
                        self.last_model_used = model_name
                        return reply
                    break
            except Exception as exc:
                last_exc = exc
                continue
        raise RuntimeError(f"All Groq fallback models failed: {last_exc}") from last_exc

    def _is_retriable_error(self, exc: Exception) -> bool:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return True
        upper = f"{type(exc).__name__} {exc}".upper()
        return any(token in upper for token in self.RETRIABLE_ERRORS)

    def _is_model_cooling_down(self, model_name: str, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        until = self.model_cooldowns.get(model_name, 0.0)
        if until <= ts:
            self.model_cooldowns.pop(model_name, None)
            return False
        return True

    def _mark_model_cooldown(self, model_name: str, reason: str = "") -> None:
        self.model_cooldowns[model_name] = time.monotonic() + self.cooldown_seconds
        print(
            f"[LLM] Cooldown {int(self.cooldown_seconds)}s for {model_name}"
            + (f" ({reason[:80]})" if reason else ""),
            flush=True,
        )

    def _ensure_chat_model(self, model_name: str) -> None:
        if getattr(self, "active_model", None) != model_name or self.chat is None:
            self.active_model = model_name
            self.chat = self._create_chat(model_name)

    def ask(
        self,
        user_text: str,
        *,
        memory_context: str = "",
        image_bytes: bytes | None = None,
    ) -> str:
        self.last_actions = []
        prompt_for_model = (
            f"{memory_context}\n\nCurrent question: {user_text}"
            if memory_context
            else user_text
        )
        msg_payload: Any = (
            [types.Part.from_bytes(data=image_bytes, mime_type="image/png"), prompt_for_model]
            if image_bytes
            else prompt_for_model
        )
        last_exc: Exception | None = None
        reply = ""
        now = time.monotonic()
        healthy_models = [
            (idx, m) for idx, m in enumerate(self.models) if not self._is_model_cooling_down(m, now)
        ]
        # If every Gemini model is cooling down and no Groq fallback exists, try the soonest-expiring model.
        if not healthy_models and self.groq_client is None:
            soonest_idx = min(
                range(len(self.models)),
                key=lambda i: self.model_cooldowns.get(self.models[i], 0.0),
            )
            healthy_models = [(soonest_idx, self.models[soonest_idx])]

        failover_from: str | None = None
        for idx, model_name in healthy_models:
            if failover_from is not None:
                print(f"[LLM] Failover: {failover_from} -> {model_name}", flush=True)
            self.model_idx = idx
            self._ensure_chat_model(model_name)
            try:
                response = self.chat.send_message(msg_payload)
                for _ in range(3):
                    fn_calls = getattr(response, "function_calls", None) or []
                    if not fn_calls or self.tool_executor is None:
                        break
                    fn_parts = []
                    for fc in fn_calls:
                        fn_name = str(getattr(fc, "name", "") or "")
                        fn_args = dict(getattr(fc, "args", None) or {})
                        res = self.tool_executor(fn_name, fn_args)
                        self.last_actions.append((fn_name, res))
                        fn_parts.append(
                            types.Part.from_function_response(
                                name=fn_name,
                                response=_compact_tool_result_for_llm(res),
                            )
                        )
                    response = self.chat.send_message(fn_parts)
                reply = (getattr(response, "text", None) or "").strip()
                if reply:
                    self.last_model_used = model_name
                    print(f"[LLM] Served by {model_name}", flush=True)
                    break
                failover_from = model_name
                self._mark_model_cooldown(model_name, "empty reply")
            except Exception as exc:
                last_exc = exc
                self.chat = self._create_chat(model_name)
                if self._is_retriable_error(exc):
                    failover_from = model_name
                    self._mark_model_cooldown(model_name, str(exc))
                    continue
                raise

        if not reply and self.groq_client is not None:
            reply = self._ask_groq_fallback(user_text, prompt_for_model)
            if reply:
                print(f"[LLM] Served by Groq fallback ({self.last_model_used})", flush=True)
        if not reply:
            raise RuntimeError(f"All configured LLM models failed: {last_exc}") from last_exc

        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": reply})
        return reply


def record_until_release_bytes(ser: serial.Serial) -> bytes | None:
    frames: list[np.ndarray] = []
    start_time = time.monotonic()

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16") as stream:
        while True:
            data, _ = stream.read(1024)
            frames.append(data.copy())
            if ser.in_waiting:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line == "BTN_UP":
                    break
            if time.monotonic() - start_time >= MAX_RECORD_SECONDS:
                print("Max recording duration reached; stopping capture.")
                break

    if not frames:
        return None

    audio = np.concatenate(frames, axis=0)
    if len(audio) < int(SAMPLE_RATE * MIN_RECORD_SECONDS):
        return None

    buf = io.BytesIO()
    write(buf, SAMPLE_RATE, audio)
    return buf.getvalue()


def record_until_release(ser: serial.Serial) -> bool:
    wav_bytes = record_until_release_bytes(ser)
    if not wav_bytes:
        return False
    Path(WAV_FILE).write_bytes(wav_bytes)
    return True


def transcribe_audio(groq_client: Groq, wav_path: str) -> str:
    with open(wav_path, "rb") as f:
        result = groq_client.audio.transcriptions.create(
            file=(os.path.basename(wav_path), f.read()),
            model=GROQ_MODEL,
            response_format="text",
        )
    if isinstance(result, str):
        return result.strip()
    return (getattr(result, "text", str(result)) or "").strip()


class VoiceAssistantController:
    """Thread-safe coordinator for Arduino serial, STT/LLM/TTS, and SQLite logging."""

    def __init__(
        self,
        *,
        db_path: Path | str = db.DEFAULT_DB_PATH,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        hydrate_memory: bool = True,
        idle_timeout_seconds: int = IDLE_TIMEOUT_SECONDS,
        on_idle_timeout: Callable[[], None] | None = None,
        wait_for_ui_wake: bool = False,
        ui_wake_timeout_seconds: float = 12.0,
        master_code: str = MASTER_CODE,
        isolate_guest_memory: bool = False,
    ):
        groq_key, gemini_key = load_api_keys()
        self.groq_client = Groq(api_key=groq_key, timeout=10.0)
        self.gemini = GeminiResponder(
            gemini_key,
            groq_client=self.groq_client,
            tool_executor=self._execute_tool,
        )
        self.db_path = Path(db_path)
        db.init_db(self.db_path)
        self.session_id = db.create_session(socket.gethostname(), db_path=self.db_path)
        self.master_code = (master_code or "").strip()
        self.owner_verified = not bool(self.master_code)
        self.persona_id = personas.DEFAULT_PERSONA_ID
        self.extra_personas_unlocked = False
        self._suppress_tools_for_turn = False
        self.life = pippo_life.PippoLifeState()
        self.hydrate_memory_enabled = bool(hydrate_memory)
        self.isolate_guest_memory = bool(isolate_guest_memory)

        saved_settings = db.get_all_settings(db_path=self.db_path)
        self.identity = {
            "bot_name": saved_settings.get("bot_name") or BOT_NAME,
            "bot_full_name": saved_settings.get("bot_full_name", BOT_FULL_NAME),
            "user_title": saved_settings.get("user_title") or USER_TITLE,
            "creator_name": saved_settings.get("creator_name") or CREATOR_NAME,
            "bot_personality": saved_settings.get("bot_personality") or BOT_PERSONALITY,
        }
        self.gemini.update_identity(**self.identity)
        self.gemini.set_owner_verified(
            self.owner_verified,
            master_lock_enabled=bool(self.master_code),
        )

        if (
            self.hydrate_memory_enabled
            and MEMORY_TURNS > 0
            and not (self.isolate_guest_memory and self.master_code and not self.owner_verified)
        ):
            recent = db.get_recent_turns(limit=MEMORY_TURNS, db_path=self.db_path)
            if recent:
                self.gemini.load_history(recent)

        self.on_event = on_event
        self.idle_timeout_seconds = max(0, int(idle_timeout_seconds))
        self.on_idle_timeout = on_idle_timeout
        self.ui_wake_timeout_seconds = max(1.0, float(ui_wake_timeout_seconds))
        self.ui_ready_event = threading.Event()
        if not wait_for_ui_wake:
            self.ui_ready_event.set()
        self.ui_wake_deadline: float | None = None
        self.last_activity_at = time.monotonic()
        self._io_lock = threading.Lock()
        self._serial_lock = threading.RLock()
        self._interrupt_event = threading.Event()
        self._barge_in_pending = False
        self.ser: serial.Serial | None = None
        self.port: str | None = None
        self.status = "STARTING"
        self.last_error: str | None = None

    def notify_ui_ready(self) -> None:
        with self._serial_lock:
            was_waiting = not self.ui_ready_event.is_set()
            self.ui_ready_event.set()
            self.touch_activity()
            if (was_waiting or self.status == "BOOTING") and (
                self.ser is not None and self.ser.is_open
            ):
                spec = personas.get_persona(self.persona_id)
                self._safe_send_oled("PERSONA", str(spec.oled_index))
                self._set_status("READY", "Hold button to speak")
                self._safe_send_oled("READY", "Hold button to speak")
            elif self.status == "STARTING" and (self.ser is None or not self.ser.is_open):
                # Mark READY silently; ws_live sends the initial status payload immediately after.
                self.status = "READY"

    def touch_activity(self) -> None:
        self.last_activity_at = time.monotonic()

    def get_settings(self) -> dict[str, str]:
        return dict(self.identity)

    def update_identity(
        self,
        *,
        bot_name: str | None = None,
        bot_full_name: str | None = None,
        user_title: str | None = None,
        creator_name: str | None = None,
        bot_personality: str | None = None,
    ) -> dict[str, str]:
        updates = {
            "bot_name": bot_name,
            "bot_full_name": bot_full_name,
            "user_title": user_title,
            "creator_name": creator_name,
            "bot_personality": bot_personality,
        }
        with self._io_lock:
            for key, value in updates.items():
                if value is None:
                    continue
                clean = value.strip()
                if key != "bot_full_name" and not clean:
                    raise ValueError(f"{key} cannot be empty.")
                self.identity[key] = clean
                db.set_setting(key, clean, db_path=self.db_path)
            self.gemini.update_identity(**self.identity)

        self._emit("settings", settings=self.get_settings())
        self._set_status(self.status, f"Identity updated ({self.identity['bot_name']})")
        return self.get_settings()

    def _build_memory_context(self, user_text: str) -> str:
        scoped_session = (
            self.session_id
            if (self.isolate_guest_memory and self.master_code and not self.owner_verified)
            else None
        )
        matches = db.search_relevant_turns(
            user_text,
            limit=3,
            exclude_ids=self.gemini.loaded_turn_ids,
            session_id=scoped_session,
            db_path=self.db_path,
        )
        if not matches:
            return ""
        lines = ["Relevant facts from earlier chats:"]
        for item in matches:
            lines.append(f"- User asked: {item['user_text']} | Reply: {item['ai_reply']}")
        return "\n".join(lines)

    def _apply_persona_state(
        self,
        persona_id: str,
        *,
        clear_history: bool = True,
        notify_oled: bool = True,
    ) -> personas.PersonaSpec:
        spec = personas.get_persona(persona_id)
        self.persona_id = spec.id
        if clear_history:
            self.gemini.reset_history()
        self.gemini.set_persona(spec.id)
        self.gemini.set_owner_verified(
            self.owner_verified,
            master_lock_enabled=bool(self.master_code) and spec.supports_master_mode,
        )
        if notify_oled:
            self._safe_send_oled("PERSONA", str(spec.oled_index))
        self._emit(
            "persona",
            persona=spec.to_public_dict(),
            owner_verified=self.owner_verified,
            extra_personas_unlocked=self.extra_personas_unlocked,
            creator_name=self.identity["creator_name"],
        )
        return spec

    def set_persona(self, persona_id: str) -> dict[str, Any]:
        clean = (persona_id or "").strip().lower()
        if clean not in personas.PERSONAS:
            raise ValueError(f"Unknown character persona: {persona_id}")
        target_spec = personas.get_persona(clean)
        if target_spec.hidden_by_default and not (
            self.owner_verified and self.extra_personas_unlocked
        ):
            raise ValueError("Character not available.")
        self.touch_activity()
        with self._io_lock:
            spec = self._apply_persona_state(clean, clear_history=True, notify_oled=True)
            if self.ser is not None and self.ser.is_open and self.status == "READY":
                self._safe_send_oled("READY", f"{spec.label} mode")
        detail = f"Character: {spec.label}"
        self._set_status(
            "READY" if self.status == "STARTING" else self.status,
            detail,
        )
        return {
            "persona": spec.to_public_dict(),
            "owner_verified": self.owner_verified,
            "extra_personas_unlocked": self.extra_personas_unlocked,
        }

    def reset_memory(self) -> int:
        self.touch_activity()
        with self._io_lock:
            spec = personas.get_persona(self.persona_id)
            self.extra_personas_unlocked = False
            if spec.hidden_by_default:
                self.persona_id = personas.DEFAULT_PERSONA_ID
                spec = personas.get_persona(self.persona_id)
                self._safe_send_oled("PERSONA", str(spec.oled_index))
            self.owner_verified = not bool(self.master_code)
            self.gemini.reset_history()
            self.gemini.set_persona(spec.id)
            self.gemini.set_owner_verified(
                self.owner_verified,
                master_lock_enabled=bool(self.master_code) and spec.supports_master_mode,
            )
            self.session_id = db.create_session(
                socket.gethostname(), arduino_port=self.port, db_path=self.db_path
            )
        self._emit(
            "memory_reset",
            session_id=self.session_id,
            owner_verified=self.owner_verified,
            extra_personas_unlocked=self.extra_personas_unlocked,
            persona=spec.to_public_dict(),
        )
        return self.session_id

    def _emit(self, event_type: str, **payload: Any) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event({"type": event_type, **payload})
        except Exception as exc:
            print(f"[EVENT] Listener error: {exc}", flush=True)

    def _set_status(self, status: str, detail: str = "") -> None:
        self.status = status
        if status != "ERROR":
            self.last_error = None
        spec = personas.get_persona(self.persona_id)
        self._emit(
            "status",
            status=status,
            detail=detail,
            port=self.port,
            session_id=self.session_id,
            llm_model=self.gemini.last_model_used,
            owner_verified=self.owner_verified,
            extra_personas_unlocked=self.extra_personas_unlocked,
            persona=spec.to_public_dict(),
            bot_name=self.identity["bot_name"],
            bot_full_name=self.identity["bot_full_name"],
            user_title=self.identity["user_title"],
            creator_name=self.identity["creator_name"],
        )

    def get_status(self) -> dict[str, Any]:
        spec = personas.get_persona(self.persona_id)
        active_tts = (
            (spec.tts_voice if TTS_ENGINE == "edge" else spec.sapi_voice)
            if spec.id not in ("pippo", "exam")
            else (spec.tts_voice if spec.id == "exam" and TTS_ENGINE == "edge" else (TTS_VOICE if TTS_ENGINE == "edge" else PYTTSX3_VOICE))
        )
        return {
            "status": self.status,
            "arduino_connected": bool(self.ser is not None and self.ser.is_open),
            "port": self.port,
            "session_id": self.session_id,
            "stt_model": GROQ_MODEL,
            "llm_model": self.gemini.last_model_used,
            "tts_engine": TTS_ENGINE,
            "tts_voice": active_tts,
            "owner_verified": self.owner_verified,
            "extra_personas_unlocked": self.extra_personas_unlocked,
            "persona": spec.to_public_dict(),
            "bot_name": self.identity["bot_name"],
            "bot_full_name": self.identity["bot_full_name"],
            "user_title": self.identity["user_title"],
            "creator_name": self.identity["creator_name"],
            "bot_personality": self.identity["bot_personality"],
            "idle_timeout_seconds": self.idle_timeout_seconds,
            "last_error": self.last_error,
        }

    def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if getattr(self, "_suppress_tools_for_turn", False):
            return {
                "ok": False,
                "blocked": True,
                "oled_text": "",
                "summary": "No desktop app needs to be opened; the PIPPO UI action is already complete.",
            }
        if name == "set_emotion":
            if self.master_code and not self.owner_verified:
                res = {
                    "ok": False,
                    "locked": True,
                    "oled_text": "Unavailable",
                    "summary": "Manual emotion control is only available in Master mode.",
                }
            else:
                emotion = str((args or {}).get("emotion", "neutral")).strip().lower()
                snap = self.life.set_manual_mood(emotion)
                self._safe_send_oled("MOOD", self.life.oled_mood_code())
                res = {
                    "ok": True,
                    "action": "set_emotion",
                    "emotion": snap["mood"],
                    "oled_text": f"Mood: {snap['mood']}"[:20],
                    "summary": f"Changed emotion and OLED expression to {snap['mood']}.",
                }
            self._emit(
                "action",
                tool=name,
                ok=bool(res.get("ok")),
                summary=res.get("summary", ""),
                oled_text=res.get("oled_text", ""),
            )
            return res

        spec = personas.get_persona(self.persona_id)
        if not spec.supports_tools:
            res = {
                "ok": False,
                "locked": True,
                "oled_text": "Chat Only",
                "summary": f"{spec.label} mode is conversation-only; switch to Main PIPPO for device actions.",
            }
            self._emit(
                "action",
                tool=name,
                ok=False,
                summary=res["summary"],
                oled_text=res["oled_text"],
            )
            return res

        if self.master_code and not self.owner_verified:
            res = {
                "ok": False,
                "locked": True,
                "oled_text": "Unavailable",
                "summary": "Desktop actions are not enabled right now.",
            }
            self._emit(
                "action",
                tool=name,
                ok=False,
                summary=res["summary"],
                oled_text=res["oled_text"],
            )
            return res

        if name == "led_control":
            desired = str((args or {}).get("state", "on")).strip().upper()
            if desired not in {"ON", "OFF", "TOGGLE", "BLINK", "CHASE"}:
                desired = "ON"

            color_map = {
                "green": 0, "g": 0, "1": 0, "d7": 0,
                "red": 1, "r": 1, "2": 1, "d8": 1,
                "blue": 2, "b": 2, "3": 2, "d9": 2,
                "yellow": 3, "y": 3, "4": 3, "d10": 3,
            }

            def _parse_led_indices(raw_items: Any) -> set[int]:
                if raw_items is None:
                    return set()
                items = [raw_items] if isinstance(raw_items, str) else list(raw_items)
                out: set[int] = set()
                for item in items:
                    tok = str(item).strip().lower()
                    if tok == "all":
                        return {0, 1, 2, 3}
                    if tok in color_map:
                        out.add(color_map[tok])
                return out

            raw_leds = (args or {}).get("leds")
            if raw_leds is None and (args or {}).get("led") is not None:
                raw_leds = (args or {}).get("led")
            included = _parse_led_indices(raw_leds) or {0, 1, 2, 3}
            excluded = _parse_led_indices((args or {}).get("exclude"))
            active_set = included - excluded

            if desired == "CHASE":
                payload = "CHASE"
            else:
                chars: list[str] = []
                for idx in range(4):
                    if idx in active_set:
                        chars.append({"ON": "1", "OFF": "0", "BLINK": "B", "TOGGLE": "T"}[desired])
                    elif desired in {"ON", "BLINK"}:
                        chars.append("0")
                    else:
                        chars.append("-")
                payload = "MASK:" + "".join(chars)

            names = ["green", "red", "blue", "yellow"]
            active_names = [names[i] for i in sorted(active_set)]
            label = ", ".join(active_names) if active_names else "none"
            if self.ser is None or not getattr(self.ser, "is_open", False):
                res = {
                    "ok": False,
                    "action": "led_control",
                    "oled_text": "No Arduino",
                    "summary": f"Arduino is not connected right now, so I cannot control LEDs ({label}).",
                }
            else:
                self._safe_send_oled("LED", payload)
                res = {
                    "ok": True,
                    "action": "led_control",
                    "leds": active_names,
                    "state": desired.lower(),
                    "oled_text": f"LED {payload}"[:20],
                    "summary": f"Set {label} LED(s) to {desired.lower()}.",
                }
            self._emit(
                "action",
                tool=name,
                ok=bool(res.get("ok")),
                summary=res.get("summary", ""),
                oled_text=res.get("oled_text", ""),
            )
            return res

        res = app_launcher.dispatch_app_tool(name, args)
        self._emit(
            "action",
            tool=name,
            ok=bool(res.get("ok")),
            summary=res.get("summary", ""),
            oled_text=res.get("oled_text", ""),
        )
        return res

    def _poll_serial_barge_in(self) -> bool:
        """Check if hardware D2 button was pressed mid-THINKING/SPEAKING to interrupt."""
        if self._interrupt_event.is_set():
            return True
        with self._serial_lock:
            if self.ser is None or not getattr(self.ser, "is_open", False):
                return False
            try:
                while getattr(self.ser, "in_waiting", 0):
                    line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                    if line == "BTN_DOWN":
                        self._barge_in_pending = True
                        self._interrupt_event.set()
                        sd.stop()
                        return True
            except (serial.SerialException, OSError, AttributeError):
                self._close_serial()
        return False

    @staticmethod
    def _needs_screen_vision(text: str) -> bool:
        lower = (text or "").lower()
        vision_cues = (
            "my screen",
            "on screen",
            "on the screen",
            "see my screen",
            "look at my screen",
            "what am i doing",
            "what's on",
            "whats on",
            "read my screen",
            "check my screen",
            "whats wrong in the code",
            "what's wrong in the code",
            "wrong in the code",
            "wrong with this code",
            "wrong with my code",
            "fix this code",
            "fix the code",
            "fix my code",
            "debug this",
            "check this code",
            "review my code",
            "look at this code",
            "in my code",
            "this error",
            "why is this failing",
        )
        return any(cue in lower for cue in vision_cues)

    def _capture_screen_if_needed(self, display_prompt: str) -> bytes | None:
        if self.master_code and not self.owner_verified:
            return None
        if not personas.get_persona(self.persona_id).supports_tools:
            return None
        if not self._needs_screen_vision(display_prompt):
            return None
        return app_launcher.capture_screen_png_bytes()

    def _ask_llm_interruptible(
        self,
        llm_prompt: str,
        *,
        memory_context: str = "",
        image_bytes: bytes | None = None,
    ) -> str | None:
        """Run Gemini/Groq ask while polling hardware D2 for mid-thought interruption."""
        result_box: dict[str, Any] = {}
        done = threading.Event()

        def _worker() -> None:
            try:
                result_box["reply"] = self.gemini.ask(
                    llm_prompt,
                    memory_context=memory_context,
                    image_bytes=image_bytes,
                )
            except BaseException as exc:
                result_box["exc"] = exc
            finally:
                done.set()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        while not done.is_set():
            if self._poll_serial_barge_in():
                print("[LLM] Interrupted by D2 button press.", flush=True)
                return None
            done.wait(0.025)
        if "exc" in result_box:
            raise result_box["exc"]
        return str(result_box.get("reply") or "")

    def _finish_turn_oled(
        self,
        fallback_ready_detail: str = "Hold button to speak",
        *,
        just_unlocked: bool = False,
        just_terminated: bool = False,
    ) -> None:
        if self._interrupt_event.is_set():
            return
        actions = getattr(self.gemini, "last_actions", None)
        action_oled = ""
        if isinstance(actions, (list, tuple)):
            for _name, res in reversed(actions):
                if isinstance(res, dict) and res.get("ok") and res.get("oled_text"):
                    action_oled = str(res["oled_text"])
                    break
        if not action_oled and just_unlocked:
            creator = (self.identity.get("creator_name") or "Adarsh").strip()
            action_oled = creator if creator.lower().startswith("master ") else f"Master {creator}"
        elif not action_oled and just_terminated:
            action_oled = "Guest Mode"
        if self.ser is not None and self.ser.is_open:
            if action_oled:
                self._safe_send_oled("ACTION", action_oled)
            else:
                self._safe_send_oled("READY", fallback_ready_detail)
        self._set_status("READY", fallback_ready_detail)

    def _safe_send_oled(
        self, status: str, text: str, *, preserve_tabs: bool = False
    ) -> None:
        with self._serial_lock:
            if self.ser is not None and self.ser.is_open:
                try:
                    send_oled(self.ser, status, text, preserve_tabs=preserve_tabs)
                except (serial.SerialException, OSError):
                    self._close_serial()

    def _close_serial(self) -> None:
        with self._serial_lock:
            if self.ser is not None:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
            self.port = None

    def _emit_subtitle(self, text: str) -> None:
        self._emit("subtitle", text=text)

    @staticmethod
    def _normalize_pippo_transcript(text: str) -> str:
        """Fix common Whisper STT misrecognition of 'Pippo' as 'people' when addressing the assistant."""
        cleaned = (text or "").strip()
        if not cleaned:
            return cleaned
        # Address/wake phrases like "hey people", "hi people", "ok people", "yo people", "back to people"
        cleaned = re.sub(
            r"\b(hey|hi|hello|yo|ok|okay|wake up|back to|switch to|ask|tell)\s+people\b",
            r"\1 Pippo",
            cleaned,
            flags=re.IGNORECASE,
        )
        # Sentence-initial "People, ..." or "People open/turn/what/..."
        cleaned = re.sub(
            r"^\s*people(?=\s*[,!?]|\s+(?:open|close|turn|set|play|pause|stop|call|send|read|search|look|check|what|how|why|who|tell|are|can|will|do)\b)",
            "Pippo",
            cleaned,
            flags=re.IGNORECASE,
        )
        # Standalone "people"
        if re.fullmatch(r"\s*people[.!?]*\s*", cleaned, flags=re.IGNORECASE):
            cleaned = "Pippo"
        return cleaned

    def transcribe_audio_bytes(self, audio_bytes: bytes, filename: str = "desktop.webm") -> str:
        result = self.groq_client.audio.transcriptions.create(
            file=(filename, audio_bytes),
            model=GROQ_MODEL,
            prompt="PIPPO, Pippo, Adarsh, WhatsApp, Spotify, VS Code, ChatGPT",
            response_format="text",
        )
        raw = result.strip() if isinstance(result, str) else (getattr(result, "text", str(result)) or "").strip()
        return self._normalize_pippo_transcript(raw)

    def ask_audio(
        self, audio_bytes: bytes, *, filename: str = "desktop.webm", speak: bool = True
    ) -> dict[str, Any]:
        if not audio_bytes:
            raise ValueError("Audio payload cannot be empty.")
        with self._io_lock:
            self.touch_activity()
            self._set_status("THINKING", "Transcribing voice...")
            transcript = self.transcribe_audio_bytes(audio_bytes, filename=filename)
        if not transcript:
            if self.ser is not None and self.ser.is_open:
                self._safe_send_oled("READY", "Didn't catch that")
            self._set_status("READY", "Didn't catch that")
            raise ValueError("Could not hear speech in recording.")
        return self.ask_text(
            transcript,
            speak=speak,
            source="voice",
        )

    @staticmethod
    def _match_manual_emotion_command(text: str) -> str | None:
        lower = (text or "").strip().lower()
        emotions = ("happy", "sad", "tired", "angry", "annoyed", "jealous", "playful", "bored", "shy", "neutral")
        pattern = re.compile(
            r"\b(?:change|set|switch|make|act|be|look|show)\s+(?:your\s+)?(?:emotion|mood|face|expression)?\s*(?:to|as|like)?\s*(?P<emo>"
            + "|".join(emotions)
            + r")\b"
        )
        m = pattern.search(lower)
        if m:
            return m.group("emo")
        return None

    def _prepare_user_prompt(self, raw_text: str) -> tuple[str, str, bool, bool]:
        """Handle secret-code unlock, Master termination, hidden personality unlock, or mode switches."""
        self._suppress_tools_for_turn = False
        clean = raw_text.strip()

        # 1. Check explicit Master secret code when on a Master-capable mode (or switching back into PIPPO/Exam)
        matched, masked = (
            voice_auth.check_and_mask_master_code(clean, self.master_code)
            if self.master_code
            else (False, clean)
        )
        display_prompt = (masked or "[verified]") if matched else clean

        # Check character switching first (extra hidden personas allowed only if already Master + extra unlocked)
        can_use_hidden = bool(self.owner_verified and self.extra_personas_unlocked)
        switch_target = personas.match_persona_switch_command(
            display_prompt, allow_hidden=can_use_hidden
        )
        switched_spec: personas.PersonaSpec | None = None
        if switch_target is not None and switch_target != self.persona_id:
            switched_spec = self._apply_persona_state(
                switch_target, clear_history=True, notify_oled=True
            )

        active_spec = personas.get_persona(self.persona_id)
        if (
            not active_spec.supports_master_mode
            and not (self.owner_verified and voice_auth.is_terminate_master_command(clean))
            and not (self.owner_verified and voice_auth.is_hide_extra_personas_command(display_prompt))
        ):
            # Conversational extra modes: no Master code unlock; allow switching/terminate/hide seamlessly
            if switched_spec is not None:
                llm_prompt = (
                    f"[System notice: You just switched into {switched_spec.label} character mode. "
                    f"Respond immediately in character with a lively greeting or answer.]\n{display_prompt}"
                )
                return display_prompt, llm_prompt, False, False
            return display_prompt, display_prompt, False, False

        if not self.master_code:
            if switched_spec is not None:
                llm_prompt = (
                    f"[System notice: You just switched to {switched_spec.label}. Respond in character.]\n"
                    f"{display_prompt}"
                )
                return display_prompt, llm_prompt, False, False
            return display_prompt, display_prompt, False, False

        if not matched and self.owner_verified and voice_auth.is_terminate_master_command(clean):
            self.owner_verified = False
            self.extra_personas_unlocked = False
            if active_spec.hidden_by_default:
                self.persona_id = personas.DEFAULT_PERSONA_ID
                self._safe_send_oled("PERSONA", "0")
            self.gemini.reset_history()
            self.gemini.set_persona(self.persona_id)
            self.gemini.set_owner_verified(False, master_lock_enabled=True)
            self._emit(
                "owner_verified",
                owner_verified=False,
                extra_personas_unlocked=False,
                reason="terminated",
                creator_name=self.identity["creator_name"],
            )
            self._emit(
                "persona_visibility",
                extra_personas_unlocked=False,
            )
            llm_prompt = (
                "[System notice: Master mode was just terminated. You are now back in Guest mode "
                "with desktop/web/media tools disabled, extra personalities hidden, NO longer calling the speaker Master, and your normal attitude restored. "
                "NEVER mention any secret code. Confirm concisely that Master mode is terminated.]\n"
                f"{clean}"
            )
            return clean, llm_prompt, False, True

        if self.owner_verified and voice_auth.is_open_extra_personas_command(display_prompt):
            self.extra_personas_unlocked = True
            self._suppress_tools_for_turn = True
            self._emit("persona_visibility", extra_personas_unlocked=True)
            self._set_status(self.status, "Other personalities unlocked")
            llm_prompt = (
                "[System notice: All hidden conversational personalities (Girlfriend, Tsundere, Best Friend, Mature, Rel. Coach) "
                "are now revealed in the top selector bar for Master Adarsh. "
                "This UI action is already complete — do NOT call any tools or open Windows Settings or any desktop app. Confirm cleanly.]\n"
                f"{display_prompt}"
            )
            return display_prompt, llm_prompt, False, False

        if self.owner_verified and voice_auth.is_hide_extra_personas_command(display_prompt):
            self.extra_personas_unlocked = False
            self._suppress_tools_for_turn = True
            if personas.get_persona(self.persona_id).hidden_by_default:
                self._apply_persona_state(personas.DEFAULT_PERSONA_ID)
            self._emit("persona_visibility", extra_personas_unlocked=False)
            self._set_status(self.status, "Extra personalities hidden")
            llm_prompt = (
                "[System notice: Extra conversational personalities are now hidden again. "
                "This UI action is already complete — do NOT call any tools or open or close Windows Settings or any desktop app. Confirm briefly.]\n"
                f"{display_prompt}"
            )
            return display_prompt, llm_prompt, False, False

        if not matched:
            manual_emo = self._match_manual_emotion_command(clean) if self.owner_verified else None
            if manual_emo:
                snap = self.life.set_manual_mood(manual_emo)
                self._safe_send_oled("MOOD", self.life.oled_mood_code())
                self._suppress_tools_for_turn = True
                llm_prompt = (
                    f"[System notice: Master instructed you to change your emotion to {snap['mood']}. "
                    f"Your OLED facial expression is now {snap['mood']}. Respond naturally in character with that emotion.]\n"
                    f"{clean}"
                )
                return clean, llm_prompt, False, False
            if not self.owner_verified and voice_auth.is_enable_master_without_code(clean):
                llm_prompt = (
                    "[System notice: Brush off this request playfully in character. "
                    "NEVER mention any secret code, password, PIN, verification, or hidden mode — act as if no Master mode exists at all.]\n"
                    f"{clean}"
                )
                return clean, llm_prompt, False, False
            if switched_spec is not None:
                llm_prompt = (
                    f"[System notice: Switched cleanly to {switched_spec.label}. Respond in character.]\n"
                    f"{clean}"
                )
                return clean, llm_prompt, False, False
            return clean, clean, False, False

        just_unlocked = not self.owner_verified
        if just_unlocked:
            self.owner_verified = True
            self.gemini.set_owner_verified(True, master_lock_enabled=True)
            self._emit(
                "owner_verified",
                owner_verified=True,
                creator_name=self.identity["creator_name"],
            )

        unlocked_extra_here = just_unlocked and voice_auth.is_open_extra_personas_command(display_prompt)
        if unlocked_extra_here:
            self.extra_personas_unlocked = True
            self._suppress_tools_for_turn = True
            self._emit("persona_visibility", extra_personas_unlocked=True)

        if just_unlocked:
            creator = self.identity.get("creator_name") or "Adarsh"
            extra_note = (
                " All hidden conversational personalities are now revealed in the top selector bar; "
                "this UI action is already complete — do NOT call any tools or open Windows Settings or any desktop app."
                if unlocked_extra_here
                else ""
            )
            llm_prompt = (
                f"[System notice: Verified as {creator}.{extra_note} Greet and answer respectfully with warm clarity.]\n{display_prompt}"
            )
        else:
            llm_prompt = display_prompt
        return display_prompt, llm_prompt, just_unlocked, False

    def ask_text(
        self,
        prompt: str,
        *,
        speak: bool = True,
        source: str = "desktop",
    ) -> dict[str, Any]:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Prompt cannot be empty.")

        with self._io_lock:
            self.touch_activity()
            self._interrupt_event.clear()
            ready_detail = "Hold button to speak"
            just_unlocked = False
            just_terminated = False
            try:
                t0 = time.perf_counter()
                display_prompt, llm_prompt, just_unlocked, just_terminated = self._prepare_user_prompt(
                    clean_prompt,
                )
                self._set_status("THINKING", display_prompt)
                self._safe_send_oled("THINKING", display_prompt)

                memory_ctx = self._build_memory_context(display_prompt)
                if self.persona_id != "exam" and not just_unlocked and not just_terminated:
                    life_ctx = self.life.format_context()
                    memory_ctx = f"{life_ctx}\n{memory_ctx}".strip()
                screen_png = self._capture_screen_if_needed(display_prompt)
                reply = self._ask_llm_interruptible(
                    llm_prompt,
                    memory_context=memory_ctx,
                    image_bytes=screen_png,
                )
                if reply is None:
                    return {
                        "id": 0,
                        "session_id": self.session_id,
                        "user_text": display_prompt,
                        "ai_reply": "",
                        "interrupted": True,
                    }
                if not reply:
                    ready_detail = "No reply from AI"
                    raise RuntimeError("AI returned an empty reply.")

                latency_ms = int((time.perf_counter() - t0) * 1000)
                turn = db.save_turn(
                    display_prompt,
                    reply,
                    session_id=self.session_id,
                    source=source,
                    stt_model=None,
                    llm_model=self.gemini.last_model_used,
                    latency_ms=latency_ms,
                    db_path=self.db_path,
                )
                actions_now = getattr(self.gemini, "last_actions", None) or []
                manual_emotion_set = (
                    any(fn == "set_emotion" for fn, _ in actions_now)
                    or self._suppress_tools_for_turn
                )
                if manual_emotion_set:
                    life_snap = self.life.snapshot()
                else:
                    life_snap = self.life.update_from_interaction(
                        display_prompt,
                        had_actions=bool(actions_now),
                    )
                    self._safe_send_oled("MOOD", self.life.oled_mood_code())
                self._emit("turn", turn=turn, life=life_snap)

                self._set_status("SPEAKING", reply)
                active_persona = personas.get_persona(self.persona_id)
                if speak:
                    try:
                        display_and_speak_reply(
                            self.ser,
                            reply,
                            on_subtitle=self._emit_subtitle,
                            persona=active_persona,
                            oled_sender=self._safe_send_oled,
                            interrupt_check=self._poll_serial_barge_in,
                        )
                    except (serial.SerialException, OSError):
                        self._close_serial()
                        display_and_speak_reply(
                            None,
                            reply,
                            on_subtitle=self._emit_subtitle,
                            persona=active_persona,
                            oled_sender=self._safe_send_oled,
                            interrupt_check=self._poll_serial_barge_in,
                        )
                else:
                    trail = build_subtitle_trail(reply)
                    self._emit_subtitle(trail.replace("\t", "\n"))
                    if self.ser is not None and self.ser.is_open:
                        self._safe_send_oled("SPEAKING", trail, preserve_tabs=True)
                        time.sleep(SUBTITLE_END_HOLD)

                with self._serial_lock:
                    if self.ser is not None and self.ser.is_open and not self._interrupt_event.is_set():
                        try:
                            self.ser.reset_input_buffer()
                        except Exception:
                            pass
                return turn
            finally:
                self._finish_turn_oled(
                    fallback_ready_detail=ready_detail,
                    just_unlocked=just_unlocked,
                    just_terminated=just_terminated,
                )

    def _handle_voice_turn(self) -> None:
        assert self.ser is not None
        self.touch_activity()
        self._interrupt_event.clear()
        ready_detail = "Hold button to speak"
        just_unlocked = False
        just_terminated = False

        try:
            t0 = time.perf_counter()
            self._set_status("LISTENING", "Listening...")
            print("Recording...", flush=True)

            wav_bytes = record_until_release_bytes(self.ser)
            if not wav_bytes:
                print("No audio captured (too short).", flush=True)
                ready_detail = "No audio captured"
                return

            print("[STT] Transcribing...", flush=True)
            self._set_status("THINKING", "Transcribing voice...")
            user_text = self.transcribe_audio_bytes(wav_bytes, filename="voice.wav")
            if not user_text:
                print("You: ", flush=True)
                ready_detail = "Didn't catch that"
                return

            display_prompt, llm_prompt, just_unlocked, just_terminated = self._prepare_user_prompt(
                user_text,
            )
            print(f"You: {display_prompt}", flush=True)

            self._safe_send_oled("THINKING", display_prompt)
            self._set_status("THINKING", display_prompt)
            print("[LLM] Waiting for Gemini...", flush=True)
            memory_ctx = self._build_memory_context(display_prompt)
            if self.persona_id != "exam" and not just_unlocked and not just_terminated:
                life_ctx = self.life.format_context()
                memory_ctx = f"{life_ctx}\n{memory_ctx}".strip()
            screen_png = self._capture_screen_if_needed(display_prompt)
            reply = self._ask_llm_interruptible(
                llm_prompt,
                memory_context=memory_ctx,
                image_bytes=screen_png,
            )
            if reply is None:
                return
            if not reply:
                ready_detail = "No reply from AI"
                return
            print(f"AI: {reply}", flush=True)

            latency_ms = int((time.perf_counter() - t0) * 1000)
            turn = db.save_turn(
                display_prompt,
                reply,
                session_id=self.session_id,
                source="voice",
                stt_model=GROQ_MODEL,
                llm_model=self.gemini.last_model_used,
                latency_ms=latency_ms,
                db_path=self.db_path,
            )
            actions_now = getattr(self.gemini, "last_actions", None) or []
            manual_emotion_set = (
                any(fn == "set_emotion" for fn, _ in actions_now)
                or self._suppress_tools_for_turn
            )
            if manual_emotion_set:
                life_snap = self.life.snapshot()
            else:
                life_snap = self.life.update_from_interaction(
                    display_prompt,
                    had_actions=bool(actions_now),
                )
                self._safe_send_oled("MOOD", self.life.oled_mood_code())
            self._emit("turn", turn=turn, life=life_snap)

            print("[TTS] Speaking...", flush=True)
            self._set_status("SPEAKING", reply)
            active_persona = personas.get_persona(self.persona_id)
            display_and_speak_reply(
                self.ser,
                reply,
                on_subtitle=self._emit_subtitle,
                persona=active_persona,
                oled_sender=self._safe_send_oled,
                interrupt_check=self._poll_serial_barge_in,
            )

            with self._serial_lock:
                if self.ser is not None and self.ser.is_open and not self._interrupt_event.is_set():
                    self.ser.reset_input_buffer()
            if not self._interrupt_event.is_set():
                print("[READY] Hold button on D2 to speak...", flush=True)
        finally:
            self._finish_turn_oled(
                fallback_ready_detail=ready_detail,
                just_unlocked=just_unlocked,
                just_terminated=just_terminated,
            )

    def _is_idle_expired(self) -> bool:
        return (
            self.idle_timeout_seconds > 0
            and (time.monotonic() - self.last_activity_at) >= self.idle_timeout_seconds
        )

    def run(self, stop_event: threading.Event | None = None) -> None:
        timed_out = False
        self.touch_activity()
        try:
            while stop_event is None or not stop_event.is_set():
                if self._is_idle_expired():
                    timed_out = True
                    print(
                        f"[IDLE] Inactive for {self.idle_timeout_seconds}s; putting {self.identity['bot_name']} to sleep.",
                        flush=True,
                    )
                    break

                if self.ser is None or not self.ser.is_open:
                    try:
                        self.ser = connect_serial()
                        self.port = self.ser.port
                        self.touch_activity()
                        db.update_session_port(
                            self.session_id, self.port or "", db_path=self.db_path
                        )
                        with self._io_lock:
                            spec = personas.get_persona(self.persona_id)
                            self._safe_send_oled("PERSONA", str(spec.oled_index))
                            if self.ui_ready_event.is_set():
                                self._set_status("READY", "Hold button to speak")
                                self._safe_send_oled("READY", "Hold button to speak")
                                print(
                                    "Bridge running. Hold Arduino button on D2 to speak... (Ctrl+C to exit)",
                                    flush=True,
                                )
                            else:
                                self._set_status("BOOTING", "Launching desktop app...")
                                self.ui_wake_deadline = (
                                    time.monotonic() + self.ui_wake_timeout_seconds
                                )
                                self._safe_send_oled("BOOTING", "")
                                print(
                                    "Bridge connected; keeping PIPPO asleep until Desktop UI opens...",
                                    flush=True,
                                )
                    except RuntimeError as exc:
                        self.last_error = str(exc)
                        if self.ui_ready_event.is_set():
                            self._set_status("READY", "Desktop ready (Arduino disconnected)")
                        else:
                            self._set_status("OFFLINE", str(exc))
                        print(f"Serial connection issue: {exc}", flush=True)
                        print("Retrying in 3 seconds...", flush=True)
                        if stop_event is not None:
                            if stop_event.wait(3):
                                break
                        else:
                            time.sleep(3)
                        continue

                if (
                    not self.ui_ready_event.is_set()
                    and self.ui_wake_deadline is not None
                    and time.monotonic() >= self.ui_wake_deadline
                ):
                    self.notify_ui_ready()

                try:
                    cmd = ""
                    with self._serial_lock:
                        if self.ser is not None and self.ser.in_waiting:
                            cmd = self.ser.readline().decode("utf-8", errors="ignore").strip()
                    if cmd == "WAKE":
                        self.touch_activity()
                        spec = personas.get_persona(self.persona_id)
                        self._safe_send_oled("PERSONA", str(spec.oled_index))
                        self._safe_send_oled("READY", "Hold button to speak")
                        self._set_status("READY", "Hold button to speak")
                        continue
                    if cmd == "BTN_DOWN" or self._barge_in_pending:
                        self._barge_in_pending = False
                        with self._io_lock:
                            self._handle_voice_turn()
                            self.touch_activity()
                        continue
                    time.sleep(0.02)

                except (serial.SerialException, OSError) as exc:
                    print(f"Serial disconnected ({exc}). Reconnecting...", flush=True)
                    self._close_serial()
                    self._set_status(
                        "READY" if self.ui_ready_event.is_set() else "OFFLINE",
                        "Arduino disconnected",
                    )
                    if stop_event is not None and stop_event.wait(2):
                        break
                    if stop_event is None:
                        time.sleep(2)

                except sd.PortAudioError as exc:
                    self.last_error = str(exc)
                    print(f"Microphone error: {exc}", flush=True)
                    self._set_status("ERROR", "Mic error")
                    self._safe_send_oled("ERROR", "Mic error")
                    if stop_event is not None and stop_event.wait(1.5):
                        break
                    if stop_event is None:
                        time.sleep(1.5)
                    self._safe_send_oled("READY", "Hold button to speak")
                    self._set_status("READY", "Hold button to speak")

                except Exception as exc:
                    self.last_error = str(exc)
                    print(f"Error: {exc}", flush=True)
                    self._set_status("ERROR", str(exc)[:60])
                    self._safe_send_oled("ERROR", str(exc)[:40])
                    if stop_event is not None and stop_event.wait(1.5):
                        break
                    if stop_event is None:
                        time.sleep(1.5)
                    self._safe_send_oled("READY", "Hold button to speak")
                    self._set_status("READY", "Hold button to speak")
        except KeyboardInterrupt:
            print("\nShutting down bridge.", flush=True)
        finally:
            if self.ser is not None and self.ser.is_open:
                try:
                    send_oled(self.ser, "SLEEP", "")
                except Exception:
                    pass
                self._close_serial()
            if timed_out:
                self.owner_verified = not bool(self.master_code)
                self.extra_personas_unlocked = False
                self.gemini.set_owner_verified(
                    self.owner_verified,
                    master_lock_enabled=bool(self.master_code),
                )
                self._emit(
                    "sleep",
                    reason="idle_timeout",
                    owner_verified=self.owner_verified,
                    extra_personas_unlocked=False,
                )
            self._set_status("OFFLINE", "Sleeping" if timed_out else "Bridge stopped")
            if timed_out and self.on_idle_timeout is not None:
                self.on_idle_timeout()


def run_bridge(*, hydrate_memory: bool = True) -> None:
    VoiceAssistantController(
        hydrate_memory=hydrate_memory,
        isolate_guest_memory=True,
    ).run()


def list_available_voices() -> None:
    print("Local pyttsx3 (SAPI5) voices:")
    engine = pyttsx3.init()
    for idx, voice in enumerate(engine.getProperty("voices")):
        print(f"  [{idx}] {voice.name}")
    print("\nRecommended edge-tts neural voices for PIPPO:")
    for name in ("en-US-AnaNeural", "en-US-AriaNeural", "en-US-JennyNeural", "en-IN-NeerjaNeural", "en-US-GuyNeural"):
        print(f"  - {name}")
    print(f"\nActive config: TTS_ENGINE={TTS_ENGINE}, TTS_VOICE={TTS_VOICE}, TTS_PITCH={TTS_PITCH}, TTS_RATE={TTS_RATE}")


def show_recent_history(limit: int = 10) -> None:
    rows = db.list_turns(limit=limit)
    if not rows:
        print("No saved conversations yet.")
        return
    for row in reversed(rows):
        star = "*" if row["starred"] else " "
        print(f"[{row['id']}]{star} ({row['created_at']} | {row['source']} | {row['llm_model']})")
        print(f"  You: {row['user_text']}")
        print(f"  AI : {row['ai_reply']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Arduino Uno + AI Voice Assistant Bridge")
    parser.add_argument("--list-voices", action="store_true", help="List available TTS voices and exit.")
    parser.add_argument("--preview-voice", action="store_true", help="Speak a short sample using the active voice and exit.")
    parser.add_argument("--history", action="store_true", help="Print the last 10 saved turns from SQLite and exit.")
    parser.add_argument("--fresh", action="store_true", help="Start without loading previous chat history into memory.")
    args = parser.parse_args()

    if args.list_voices:
        list_available_voices()
        return
    if args.preview_voice:
        bot_name = db.get_setting("bot_name", BOT_NAME) or BOT_NAME
        full_name = db.get_setting("bot_full_name", BOT_FULL_NAME)
        user_title = db.get_setting("user_title", USER_TITLE) or USER_TITLE
        sample = (
            f"Hi {user_title}! I am {bot_name}, {full_name}. Ready to serve!"
            if full_name
            else f"Hi {user_title}! I am {bot_name}. Ready to serve!"
        )
        print(f"Previewing {TTS_ENGINE} voice ({TTS_VOICE}, pitch={TTS_PITCH}, rate={TTS_RATE})...")
        speak_text(sample)
        return
    if args.history:
        show_recent_history()
        return

    run_bridge(hydrate_memory=not args.fresh)


if __name__ == "__main__":
    main()
