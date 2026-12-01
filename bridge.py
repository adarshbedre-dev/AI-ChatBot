import argparse
import asyncio
from collections import deque
import os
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

import db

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
SUBTITLE_END_HOLD = 1.2
SERIAL_CHUNK_BYTES = 32
SERIAL_FAST_THRESHOLD = 55
WAV_FILE = str(BASE_DIR / "temp_input.wav")

GROQ_MODEL = os.getenv("GROQ_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"
MEMORY_TURNS = max(0, int(os.getenv("MEMORY_TURNS", "6")))
GROQ_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv("GROQ_FALLBACK_MODELS", "openai/gpt-oss-20b,qwen/qwen3.8-27b").split(",")
    if m.strip()
] or ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = [
    GEMINI_MODEL,
    "gemini-flash-latest",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
]

TTS_ENGINE = (os.getenv("TTS_ENGINE", "edge").strip().lower() or "edge")
TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AnaNeural").strip() or "en-US-AnaNeural"
TTS_PITCH = os.getenv("TTS_PITCH", "+12Hz").strip() or "+12Hz"
TTS_RATE = os.getenv("TTS_RATE", "+8%").strip() or "+8%"
PYTTSX3_VOICE = os.getenv("PYTTSX3_VOICE", "zira").strip() or "zira"
PYTTSX3_RATE = int(os.getenv("PYTTSX3_RATE", "205"))
PYTTSX3_PITCH = int(os.getenv("PYTTSX3_PITCH", "6"))
EDGE_SAMPLE_RATE = 24000

SYSTEM_INSTRUCTION = (
    "Reply in 1 to 2 short, conversational sentences without markdown or emojis."
)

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


def _start_tts_stream_process(text: str) -> tuple[subprocess.Popen, int] | tuple[None, int]:
    clean = text.strip()
    if not clean:
        return None, 0
    # Run pyttsx3 in a short-lived unbuffered subprocess so Windows SAPI5 COM
    # state cannot deadlock the main loop and word boundaries stream live.
    prefix = f"<pitch absmiddle='{PYTTSX3_PITCH}'>" if PYTTSX3_PITCH != 0 else ""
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
            PYTTSX3_VOICE,
            str(PYTTSX3_RATE),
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


def _decode_mp3_to_pcm(mp3_bytes: bytes) -> np.ndarray:
    ffmpeg_bin = shutil.which("ffmpeg")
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


def _speak_with_edge(ser: serial.Serial | None, clean_reply: str) -> bool:
    if edge_tts is None:
        return False
    try:
        mp3_bytes, boundaries = asyncio.run(
            _fetch_edge_tts(clean_reply, TTS_VOICE, TTS_RATE, TTS_PITCH)
        )
        if not mp3_bytes:
            return False
        pcm = _decode_mp3_to_pcm(mp3_bytes)
        if len(pcm) == 0:
            return False
    except Exception as exc:
        print(f"[TTS] edge-tts unavailable ({exc}); falling back to pyttsx3.", flush=True)
        return False

    checkpoints = _map_word_checkpoints(clean_reply, boundaries)
    duration_s = len(pcm) / float(EDGE_SAMPLE_RATE)

    last_sent_end = 0
    last_oled_at = time.monotonic()
    cp_idx = 0

    sd.play(pcm, samplerate=EDGE_SAMPLE_RATE)
    play_start = time.monotonic()

    try:
        while True:
            elapsed = time.monotonic() - play_start
            while cp_idx < len(checkpoints) and checkpoints[cp_idx][0] <= elapsed:
                cp_idx += 1

            target_end = checkpoints[cp_idx - 1][1] if cp_idx > 0 else 0
            if (
                ser is not None
                and target_end > last_sent_end
                and (time.monotonic() - last_oled_at >= SUBTITLE_MIN_INTERVAL)
            ):
                trail = build_subtitle_trail(clean_reply[:target_end])
                send_oled(ser, "SPEAKING", trail, preserve_tabs=True)
                last_sent_end = target_end
                last_oled_at = time.monotonic()

            if elapsed >= duration_s:
                break
            time.sleep(0.02)

        sd.wait()
        if ser is not None and last_sent_end < len(clean_reply):
            send_oled(ser, "SPEAKING", build_subtitle_trail(clean_reply), preserve_tabs=True)
        if ser is not None:
            time.sleep(SUBTITLE_END_HOLD)
        return True
    except Exception:
        sd.stop()
        raise


def speak_text(text: str) -> None:
    clean = _normalize_ascii(text)
    if not clean:
        return
    if TTS_ENGINE == "edge" and _speak_with_edge(None, clean):
        return
    proc, _ = _start_tts_stream_process(clean)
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


def display_and_speak_reply(ser: serial.Serial, reply: str) -> None:
    clean_reply = _normalize_ascii(reply)
    if not clean_reply:
        return

    # Start sliding Emo eyes up immediately while TTS initializes
    send_oled(ser, "SPEAKING", "")

    if TTS_ENGINE == "edge" and _speak_with_edge(ser, clean_reply):
        return

    proc, _ = _start_tts_stream_process(clean_reply)
    if proc is None or proc.stdout is None:
        send_oled(ser, "SPEAKING", build_subtitle_trail(clean_reply), preserve_tabs=True)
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
                    send_oled(ser, "SPEAKING", trail, preserve_tabs=True)
                    last_sent_end = snapped
                    last_oled_at = time.monotonic()

            if is_done and proc.poll() is not None:
                break

            time.sleep(0.02)

        if last_sent_end < len(clean_reply):
            trail = build_subtitle_trail(clean_reply)
            send_oled(ser, "SPEAKING", trail, preserve_tabs=True)

        time.sleep(SUBTITLE_END_HOLD)
    except Exception:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise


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
        "quota",
        "rate_limit",
    )

    def __init__(self, api_key: str, groq_client: Groq | None = None):
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=10000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self.groq_client = groq_client
        self.models = list(dict.fromkeys(GEMINI_FALLBACK_MODELS))
        self.model_idx = 0
        self.last_model_used = self.models[self.model_idx]
        self.history: deque[dict[str, str]] = deque(maxlen=max(4, MEMORY_TURNS * 2))
        self.loaded_turn_ids: set[int] = set()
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

    def _create_chat(self, model_name: str):
        gemini_history = [
            types.Content(
                role="model" if msg["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=msg["content"])],
            )
            for msg in self.history
        ]
        return self.client.chats.create(
            model=model_name,
            history=gemini_history or None,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                max_output_tokens=160,
            ),
        )

    def _ask_groq_fallback(self, user_text: str, prompt_for_model: str) -> str:
        if self.groq_client is None:
            raise RuntimeError("No Groq fallback client available.")
        messages = [{"role": "system", "content": SYSTEM_INSTRUCTION}]
        messages.extend(self.history)
        messages.append({"role": "user", "content": prompt_for_model})

        last_exc: Exception | None = None
        for model_name in GROQ_FALLBACK_MODELS:
            print(f"Gemini unavailable; using Groq ({model_name})...", flush=True)
            try:
                resp = self.groq_client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    max_tokens=256,
                )
                reply = (resp.choices[0].message.content or "").strip()
                if reply:
                    self.last_model_used = model_name
                    return reply
            except Exception as exc:
                last_exc = exc
                continue
        raise RuntimeError(f"All Groq fallback models failed: {last_exc}") from last_exc

    def ask(self, user_text: str, *, memory_context: str = "") -> str:
        prompt_for_model = (
            f"{memory_context}\n\nCurrent question: {user_text}"
            if memory_context
            else user_text
        )
        last_exc: Exception | None = None
        reply = ""
        for offset in range(len(self.models)):
            idx = (self.model_idx + offset) % len(self.models)
            model_name = self.models[idx]
            if idx != self.model_idx:
                print(f"Switching Gemini model to {model_name}...", flush=True)
                self.model_idx = idx
                self.chat = self._create_chat(model_name)
            try:
                response = self.chat.send_message(prompt_for_model)
                reply = (response.text or "").strip()
                if reply:
                    self.last_model_used = model_name
                break
            except Exception as exc:
                last_exc = exc
                err_str = str(exc)
                if any(code in err_str for code in self.RETRIABLE_ERRORS):
                    continue
                raise

        if not reply and self.groq_client is not None:
            reply = self._ask_groq_fallback(user_text, prompt_for_model)
        if not reply:
            raise RuntimeError(f"All configured LLM models failed: {last_exc}") from last_exc

        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": reply})
        return reply


def record_until_release(ser: serial.Serial) -> bool:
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
        return False

    audio = np.concatenate(frames, axis=0)
    if len(audio) < int(SAMPLE_RATE * MIN_RECORD_SECONDS):
        return False

    write(WAV_FILE, SAMPLE_RATE, audio)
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
    ):
        groq_key, gemini_key = load_api_keys()
        self.groq_client = Groq(api_key=groq_key, timeout=10.0)
        self.gemini = GeminiResponder(gemini_key, groq_client=self.groq_client)
        self.db_path = Path(db_path)
        db.init_db(self.db_path)
        self.session_id = db.create_session(socket.gethostname(), db_path=self.db_path)

        if hydrate_memory and MEMORY_TURNS > 0:
            recent = db.get_recent_turns(limit=MEMORY_TURNS, db_path=self.db_path)
            if recent:
                self.gemini.load_history(recent)

        self.on_event = on_event
        self._io_lock = threading.Lock()
        self.ser: serial.Serial | None = None
        self.port: str | None = None
        self.status = "STARTING"
        self.last_error: str | None = None

    def _build_memory_context(self, user_text: str) -> str:
        matches = db.search_relevant_turns(
            user_text,
            limit=3,
            exclude_ids=self.gemini.loaded_turn_ids,
            db_path=self.db_path,
        )
        if not matches:
            return ""
        lines = ["Relevant facts from earlier chats:"]
        for item in matches:
            lines.append(f"- User asked: {item['user_text']} | Reply: {item['ai_reply']}")
        return "\n".join(lines)

    def reset_memory(self) -> None:
        with self._io_lock:
            self.gemini.reset_history()
        self._emit("memory_reset")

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
        self._emit(
            "status",
            status=status,
            detail=detail,
            port=self.port,
            llm_model=self.gemini.last_model_used,
        )

    def get_status(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "arduino_connected": bool(self.ser is not None and self.ser.is_open),
            "port": self.port,
            "session_id": self.session_id,
            "stt_model": GROQ_MODEL,
            "llm_model": self.gemini.last_model_used,
            "tts_engine": TTS_ENGINE,
            "tts_voice": TTS_VOICE if TTS_ENGINE == "edge" else PYTTSX3_VOICE,
            "last_error": self.last_error,
        }

    def _safe_send_oled(self, status: str, text: str) -> None:
        if self.ser is not None and self.ser.is_open:
            try:
                send_oled(self.ser, status, text)
            except (serial.SerialException, OSError):
                self._close_serial()

    def _close_serial(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.port = None

    def ask_text(
        self, prompt: str, *, speak: bool = True, source: str = "desktop"
    ) -> dict[str, Any]:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Prompt cannot be empty.")

        with self._io_lock:
            t0 = time.perf_counter()
            self._set_status("THINKING", clean_prompt)
            self._safe_send_oled("THINKING", clean_prompt)

            memory_ctx = self._build_memory_context(clean_prompt)
            reply = self.gemini.ask(clean_prompt, memory_context=memory_ctx)
            if not reply:
                self._safe_send_oled("READY", "No reply from AI")
                self._set_status("READY", "No reply from AI")
                raise RuntimeError("AI returned an empty reply.")

            latency_ms = int((time.perf_counter() - t0) * 1000)
            turn = db.save_turn(
                clean_prompt,
                reply,
                session_id=self.session_id,
                source=source,
                stt_model=None,
                llm_model=self.gemini.last_model_used,
                latency_ms=latency_ms,
                db_path=self.db_path,
            )
            self._emit("turn", turn=turn)

            self._set_status("SPEAKING", reply)
            if speak:
                if self.ser is not None and self.ser.is_open:
                    try:
                        display_and_speak_reply(self.ser, reply)
                    except (serial.SerialException, OSError):
                        self._close_serial()
                        speak_text(reply)
                else:
                    speak_text(reply)
            elif self.ser is not None and self.ser.is_open:
                self._safe_send_oled("SPEAKING", build_subtitle_trail(reply))
                time.sleep(SUBTITLE_END_HOLD)

            if self.ser is not None and self.ser.is_open:
                try:
                    self.ser.reset_input_buffer()
                except Exception:
                    pass
                self._safe_send_oled("READY", "Hold button to speak")
            self._set_status("READY", "Hold button to speak")
            return turn

    def _handle_voice_turn(self) -> None:
        assert self.ser is not None
        t0 = time.perf_counter()
        self._set_status("LISTENING", "Listening...")
        print("Recording...", flush=True)

        has_audio = record_until_release(self.ser)
        if not has_audio:
            print("No audio captured (too short).", flush=True)
            self._safe_send_oled("READY", "No audio captured")
            self._set_status("READY", "No audio captured")
            return

        print("[STT] Transcribing...", flush=True)
        self._set_status("THINKING", "Transcribing voice...")
        user_text = transcribe_audio(self.groq_client, WAV_FILE)
        print(f"You: {user_text}", flush=True)
        if not user_text:
            self._safe_send_oled("READY", "Didn't catch that")
            self._set_status("READY", "Didn't catch that")
            return

        self._safe_send_oled("THINKING", user_text)
        self._set_status("THINKING", user_text)
        print("[LLM] Waiting for Gemini...", flush=True)
        memory_ctx = self._build_memory_context(user_text)
        reply = self.gemini.ask(user_text, memory_context=memory_ctx)
        if not reply:
            self._safe_send_oled("READY", "No reply from AI")
            self._set_status("READY", "No reply from AI")
            return
        print(f"AI: {reply}", flush=True)

        latency_ms = int((time.perf_counter() - t0) * 1000)
        turn = db.save_turn(
            user_text,
            reply,
            session_id=self.session_id,
            source="voice",
            stt_model=GROQ_MODEL,
            llm_model=self.gemini.last_model_used,
            latency_ms=latency_ms,
            db_path=self.db_path,
        )
        self._emit("turn", turn=turn)

        print("[TTS] Speaking...", flush=True)
        self._set_status("SPEAKING", reply)
        display_and_speak_reply(self.ser, reply)

        self.ser.reset_input_buffer()
        self._safe_send_oled("READY", "Hold button to speak")
        self._set_status("READY", "Hold button to speak")
        print("[READY] Hold button on D2 to speak...", flush=True)

    def run(self, stop_event: threading.Event | None = None) -> None:
        try:
            while stop_event is None or not stop_event.is_set():
                if self.ser is None or not self.ser.is_open:
                    try:
                        self.ser = connect_serial()
                        self.port = self.ser.port
                        db.update_session_port(
                            self.session_id, self.port or "", db_path=self.db_path
                        )
                        send_oled(self.ser, "READY", "Hold button to speak")
                        self._set_status("READY", "Hold button to speak")
                        print(
                            "Bridge running. Hold Arduino button on D2 to speak... (Ctrl+C to exit)",
                            flush=True,
                        )
                    except RuntimeError as exc:
                        self.last_error = str(exc)
                        self._set_status("OFFLINE", str(exc))
                        print(f"Serial connection issue: {exc}", flush=True)
                        print("Retrying in 3 seconds...", flush=True)
                        if stop_event is not None:
                            if stop_event.wait(3):
                                break
                        else:
                            time.sleep(3)
                        continue

                try:
                    with self._io_lock:
                        if self.ser is None or not self.ser.in_waiting:
                            cmd = ""
                        else:
                            cmd = self.ser.readline().decode("utf-8", errors="ignore").strip()
                        if cmd == "BTN_DOWN":
                            self._handle_voice_turn()
                            continue
                    time.sleep(0.02)

                except (serial.SerialException, OSError) as exc:
                    print(f"Serial disconnected ({exc}). Reconnecting...", flush=True)
                    self._close_serial()
                    self._set_status("OFFLINE", "Arduino disconnected")
                    time.sleep(2)

                except sd.PortAudioError as exc:
                    self.last_error = str(exc)
                    print(f"Microphone error: {exc}", flush=True)
                    self._set_status("ERROR", "Mic error")
                    self._safe_send_oled("ERROR", "Mic error")
                    time.sleep(1.5)
                    self._safe_send_oled("READY", "Hold button to speak")
                    self._set_status("READY", "Hold button to speak")

                except Exception as exc:
                    self.last_error = str(exc)
                    print(f"Error: {exc}", flush=True)
                    self._set_status("ERROR", str(exc)[:60])
                    self._safe_send_oled("ERROR", str(exc)[:40])
                    time.sleep(1.5)
                    self._safe_send_oled("READY", "Hold button to speak")
                    self._set_status("READY", "Hold button to speak")
        except KeyboardInterrupt:
            print("\nShutting down bridge.", flush=True)
        finally:
            if self.ser is not None and self.ser.is_open:
                try:
                    send_oled(self.ser, "OFFLINE", "Bridge stopped")
                except Exception:
                    pass
                self._close_serial()
            self._set_status("OFFLINE", "Bridge stopped")


def run_bridge(*, hydrate_memory: bool = True) -> None:
    VoiceAssistantController(hydrate_memory=hydrate_memory).run()


def list_available_voices() -> None:
    print("Local pyttsx3 (SAPI5) voices:")
    engine = pyttsx3.init()
    for idx, voice in enumerate(engine.getProperty("voices")):
        print(f"  [{idx}] {voice.name}")
    print("\nRecommended edge-tts cute/EMO neural voices:")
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
        sample = "Hi! I am your Emo voice assistant. Everything is ready!"
        print(f"Previewing {TTS_ENGINE} voice ({TTS_VOICE}, pitch={TTS_PITCH}, rate={TTS_RATE})...")
        speak_text(sample)
        return
    if args.history:
        show_recent_history()
        return

    run_bridge(hydrate_memory=not args.fresh)


if __name__ == "__main__":
    main()
