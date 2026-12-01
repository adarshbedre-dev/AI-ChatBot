import os
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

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
GROQ_FALLBACK_LLM = os.getenv("GROQ_FALLBACK_LLM", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = [
    GEMINI_MODEL,
    "gemini-flash-latest",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
]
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


def _start_tts_stream_process(text: str) -> subprocess.Popen | None:
    clean = text.strip()
    if not clean:
        return None
    # Run pyttsx3 in a short-lived unbuffered subprocess so Windows SAPI5 COM
    # state cannot deadlock the main loop and word boundaries stream live.
    script = (
        "import sys, pyttsx3\n"
        "e = pyttsx3.init()\n"
        "def on_word(name, location, length):\n"
        "    print('W', location + length, flush=True)\n"
        "e.connect('started-word', on_word)\n"
        "e.say(sys.argv[1])\n"
        "e.runAndWait()\n"
        "print('DONE', flush=True)\n"
    )
    return subprocess.Popen(
        [sys.executable, "-u", "-c", script, clean],
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


def speak_text(text: str) -> None:
    proc = _start_tts_stream_process(text)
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

    proc = _start_tts_stream_process(clean_reply)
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

    last_sent_end = -1
    last_oled_at = time.monotonic()
    tts_deadline = time.monotonic() + 25.0

    # Start sliding Emo eyes up immediately while TTS initializes
    send_oled(ser, "SPEAKING", "")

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
        self.chat = self._create_chat(self.models[self.model_idx])

    def _create_chat(self, model_name: str):
        return self.client.chats.create(
            model=model_name,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                max_output_tokens=120,
            ),
        )

    def _ask_groq_fallback(self, user_text: str) -> str:
        if self.groq_client is None:
            raise RuntimeError("No Groq fallback client available.")
        print(f"Gemini unavailable; falling back to Groq ({GROQ_FALLBACK_LLM})...", flush=True)
        resp = self.groq_client.chat.completions.create(
            model=GROQ_FALLBACK_LLM,
            messages=[
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": user_text},
            ],
            max_tokens=256,
        )
        return (resp.choices[0].message.content or "").strip()

    def ask(self, user_text: str) -> str:
        last_exc: Exception | None = None
        for offset in range(len(self.models)):
            idx = (self.model_idx + offset) % len(self.models)
            model_name = self.models[idx]
            if idx != self.model_idx:
                print(f"Switching Gemini model to {model_name}...", flush=True)
                self.model_idx = idx
                self.chat = self._create_chat(model_name)
            try:
                response = self.chat.send_message(user_text)
                return (response.text or "").strip()
            except Exception as exc:
                last_exc = exc
                err_str = str(exc)
                if any(code in err_str for code in ("404", "503", "504", "NOT_FOUND", "UNAVAILABLE", "DEADLINE_EXCEEDED")):
                    continue
                raise
        if self.groq_client is not None:
            return self._ask_groq_fallback(user_text)
        raise RuntimeError(f"All configured Gemini models failed: {last_exc}") from last_exc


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


def run_bridge() -> None:
    groq_key, gemini_key = load_api_keys()
    groq_client = Groq(api_key=groq_key, timeout=10.0)
    gemini = GeminiResponder(gemini_key, groq_client=groq_client)

    ser: serial.Serial | None = None
    try:
        while True:
            if ser is None or not ser.is_open:
                try:
                    ser = connect_serial()
                    send_oled(ser, "READY", "Hold button to speak")
                    print("Bridge running. Hold Arduino button on D2 to speak... (Ctrl+C to exit)", flush=True)
                except RuntimeError as exc:
                    print(f"Serial connection issue: {exc}", flush=True)
                    print("Retrying in 3 seconds...", flush=True)
                    time.sleep(3)
                    continue

            try:
                if not ser.in_waiting:
                    time.sleep(0.02)
                    continue

                cmd = ser.readline().decode("utf-8", errors="ignore").strip()
                if cmd != "BTN_DOWN":
                    continue

                print("Recording...", flush=True)
                has_audio = record_until_release(ser)
                if not has_audio:
                    print("No audio captured (too short).", flush=True)
                    send_oled(ser, "READY", "No audio captured")
                    continue

                # 1. Speech-to-Text via Groq Whisper
                print("[STT] Transcribing...", flush=True)
                user_text = transcribe_audio(groq_client, WAV_FILE)
                print(f"You: {user_text}", flush=True)
                if not user_text:
                    send_oled(ser, "READY", "Didn't catch that")
                    continue

                # 2. LLM response via Gemini
                send_oled(ser, "THINKING", user_text)
                print("[LLM] Waiting for Gemini...", flush=True)
                reply = gemini.ask(user_text)
                if not reply:
                    send_oled(ser, "READY", "No reply from AI")
                    continue
                print(f"AI: {reply}", flush=True)

                # 3. OLED + Voice output (auto-paged across 128x64 screen)
                print("[TTS] Speaking...", flush=True)
                display_and_speak_reply(ser, reply)

                ser.reset_input_buffer()
                send_oled(ser, "READY", "Hold button to speak")
                print("[READY] Hold button on D2 to speak...", flush=True)

            except (serial.SerialException, OSError) as exc:
                print(f"Serial disconnected ({exc}). Reconnecting...")
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                time.sleep(2)

            except sd.PortAudioError as exc:
                print(f"Microphone error: {exc}")
                send_oled(ser, "ERROR", "Mic error")
                time.sleep(1.5)
                send_oled(ser, "READY", "Hold button to speak")

            except Exception as exc:
                print(f"Error: {exc}")
                try:
                    send_oled(ser, "ERROR", str(exc)[:40])
                    time.sleep(1.5)
                    send_oled(ser, "READY", "Hold button to speak")
                except (serial.SerialException, OSError):
                    ser = None
    except KeyboardInterrupt:
        print("\nShutting down bridge.")
    finally:
        if ser is not None and ser.is_open:
            try:
                send_oled(ser, "OFFLINE", "Bridge stopped")
            except Exception:
                pass
            ser.close()


if __name__ == "__main__":
    run_bridge()
