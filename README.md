# Emo AI Voice Assistant (Arduino Uno + Python + FastAPI)

An expressive desktop AI voice assistant powered by an **Arduino Uno**, a **`0.96"` monochrome I2C OLED (`128x64`)**, **Groq Whisper**, **Google Gemini**, **`edge-tts`**, and a **FastAPI + SQLite** backend with cross-session memory.

---

## Features

- **Emo-Inspired OLED Face ([arduino_voice_bot.ino](arduino_voice_bot/arduino_voice_bot.ino)):**
  - Animated rounded-square eyes (`fillRoundRect`) with natural idle blinking & glances.
  - Smooth ease-out slide transitions: eyes slide up during `LISTENING` and `SPEAKING`, and slide down to center with animated thinking brows/dots during `THINKING`.
  - Zero dynamic `String` heap allocations so it runs safely within the Arduino Uno's `2 KB` SRAM.
- **Voice-Synced Live Subtitles ([bridge.py](bridge.py)):**
  - Streams word-by-word `WordBoundary` timestamps from `edge-tts` (or `started-word` from `pyttsx3`) so the OLED scrolls a `4`-line subtitle trail in sync with speech.
- **Cute EMO Voice + Offline Fallback:**
  - Defaults to `edge-tts` (`en-US-AnaNeural`, `TTS_PITCH=+12Hz`, `TTS_RATE=+8%`) decoded via `ffmpeg` and played through `sounddevice`.
  - Automatically falls back to offline `pyttsx3` (`Microsoft Zira` with SAPI5 pitch/rate tuning) if offline or `ffmpeg` is unavailable.
- **Quota-Resilient Multi-Model LLM Chain:**
  - Primary: `gemini-3.5-flash-lite` with automatic fallback across `gemini-flash-latest`, `gemini-3.5-flash`, and `gemini-3.6-flash`, and instant fallback to Groq (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`) on `404`/`429`/`503`/`504` errors while preserving conversation history.
- **Persistent SQLite Memory ([db.py](db.py)):**
  - Stores all `sessions` and `turns` in `assistant.db` (WAL mode) with starring, tags, notes, keyword search, and JSON/CSV export.
  - Hydrates the last `MEMORY_TURNS` (`6`) turns on startup and searches older/starred turns for relevant facts across restarts.
- **FastAPI + WebSocket Server ([server.py](server.py)):**
  - Runs the Arduino bridge in a background thread alongside REST endpoints and `WS /ws/live` for real-time status and transcript updates.

---

## Hardware Setup

| Component | Wiring / Notes |
|---|---|
| **Controller** | Arduino Uno over USB Serial (`115200` baud, auto-detected) |
| **0.96" OLED (`0x3C`)** | `SDA -> A4`, `SCL -> A5`, `VCC -> 5V/3.3V`, `GND -> GND` |
| **Push-to-Talk Button** | `D2` with external `10kΩ` pull-up resistor to `5V` and `100µF` capacitor to `GND` (`releaseCooldown = 700 ms`, `pressDebounce = 30 ms`) |
| **Audio** | Laptop/Host microphone & speakers (`sounddevice`) |

> **Arduino Libraries Required:** `Wire`, `Adafruit_GFX`, and `Adafruit_SSD1306`.

---

## Software Setup

1. **Create/activate a virtual environment & install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   *(Ensure `ffmpeg` is installed and on your `PATH` for `edge-tts` playback; otherwise it falls back to `pyttsx3`.)*

2. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` and add your keys:
   ```env
   GROQ_API_KEY=your_groq_api_key_here
   GEMINI_API_KEY=your_gemini_api_key_here
   ```
   Optional overrides in [.env.example](.env.example) include `ARDUINO_PORT`, `GEMINI_MODEL`, `GROQ_FALLBACK_MODELS`, `MEMORY_TURNS`, `TTS_ENGINE`, `TTS_VOICE`, `TTS_PITCH`, `TTS_RATE`, `SERVER_HOST`, and `SERVER_PORT`.

3. **Upload Arduino sketch:**
   Open [arduino_voice_bot/arduino_voice_bot.ino](arduino_voice_bot/arduino_voice_bot.ino) in Arduino IDE, select **Arduino Uno** and its COM port, click **Upload**, and close the Serial Monitor before starting Python.

---

## Usage

### Launch Desktop App (Recommended)
```powershell
python launch_app.py
```
Automatically starts [server.py](server.py) (if not already running locally) and opens the minimal **PIPPO** dashboard in a standalone desktop window. To connect to a Raspberry Pi 3 on your network later:
```powershell
python launch_app.py --url http://raspberrypi.local:8000
```

### One-Tap Auto-Wake Daemon (Hands-Free Button Start)
```powershell
python pippo_daemon.py --install-startup
```
Installs a silent `pythonw.exe` background launcher in Windows Startup (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PippoWakeDaemon.vbs`) so no manual terminal is needed. While idle, PIPPO sleeps (`z Z`). One tap on `D2` makes PIPPO peek with one eye, launches [launch_app.py](launch_app.py), keeps PIPPO sleeping during boot (or grumpily disturbed if pressed again), and wakes PIPPO once the Desktop App opens. After 4 minutes of inactivity (`IDLE_TIMEOUT_SECONDS=240`), PIPPO automatically goes back to sleep. Remove the startup script anytime with `python pippo_daemon.py --remove-startup`.

### Run Full Server + Arduino Bridge
```powershell
python server.py
```
Starts both the Arduino hardware bridge and the FastAPI server on `http://localhost:8000` (UI at `/`, API docs at `/docs`, live WebSocket at `/ws/live`). Set `RUN_BRIDGE=0` to run the API server without serial hardware.

### Run Standalone Bridge CLI
```powershell
python bridge.py                  # Start voice assistant loop
python bridge.py --list-voices    # Show local SAPI5 & edge-tts voice options
python bridge.py --preview-voice  # Hear a sample with current voice settings
python bridge.py --history        # Print the last 10 saved turns from SQLite
python bridge.py --fresh          # Start without loading prior turns into RAM
```

### API Endpoints ([server.py](server.py))
- `GET /api/health` — Server health & active DB path
- `GET /api/status` — Live bot state, Arduino port, and active models
- `GET /api/turns` — Search (`?q=`), filter (`?starred=true`, `?source=voice|desktop`), and paginate (`?limit=&offset=`)
- `POST /api/ask` — Send a text prompt (`{"prompt": "...", "speak": true}`)
- `POST /api/chat/reset` — Clear in-RAM chat window without deleting SQLite logs
- `PATCH /api/turns/{id}` — Star, tag, or add notes to a saved turn
- `DELETE /api/turns/{id}` — Delete a turn
- `GET /api/export?format=json|csv` — Export stored history
- `WS /ws/live` — Real-time `status`, `turn`, `turn_updated`, and `turn_deleted` stream

---

## Project Structure

```text
voice-assistant/
├── arduino_voice_bot/
│   └── arduino_voice_bot.ino   # Uno firmware (Emo eyes, D2 cooldown, 0x3C OLED)
├── static/
│   ├── index.html              # Minimal Emo Companion Dashboard UI
│   ├── styles.css              # Dark OLED theme & CSS Emo eye animations
│   └── app.js                  # Live WebSocket client, search, tags/notes & export
├── tests/
│   ├── test_milestone1.py      # SQLite CRUD & controller unit tests
│   ├── test_milestone2.py      # Memory recall, REST API & WebSocket tests
│   └── test_milestone3.py      # Static dashboard serving & launcher tests
├── bridge.py                   # Serial bridge, STT, LLM fallback, TTS & word sync
├── db.py                       # SQLite persistence & cross-session memory queries
├── launch_app.py               # Standalone Desktop App window launcher
├── server.py                   # FastAPI + WebSocket backend
├── requirements.txt            # Python dependencies
├── .env.example                # Environment variable template
└── .gitignore
```

---

## Running Tests

```powershell
python -m unittest discover -s tests -v
```
