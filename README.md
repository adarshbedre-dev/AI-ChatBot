# PIPPO — AI Voice Assistant & Companion (Arduino Uno + FastAPI + Desktop App)

**PIPPO** (*Paragon of Inescapable Pain, Pyres & Omega*) is a hardware-accelerated desktop AI voice companion powered by an **Arduino Uno**, a **`0.96"` monochrome I2C OLED (`128x64`)**, **4-color status LEDs**, **Groq Whisper**, **Google Gemini**, **`edge-tts`**, and a **FastAPI + SQLite** backend with live WebSocket streaming, **Personal Bot Mode secret-code verification**, **desktop app/media/device control**, **screen vision**, **living emotion engine**, and **switchable character personalities** with custom voices, UI themes, and matching OLED faces.

---

## Architecture Pipeline

```mermaid
flowchart LR
    HW["Arduino Uno (D2 Button + 0.96-inch OLED + 4 LEDs)"] <-->|"115200 baud Serial"| Bridge["bridge.py (Controller & Audio)"]
    Daemon["pippo_daemon.py / laptop_mode.py"] -->|"Launches Desktop App"| Launcher["launch_app.py (Edge/Chrome --app)"]
    Bridge -->|"16 kHz WAV"| STT["Groq Whisper (whisper-large-v3-turbo)"]
    STT --> Router["Prompt Router (voice_auth.py + personas.py)"]
    Router --> LLM["Google Gemini + Groq Fallback"]
    LLM -->|"Personal Bot Mode Only"| Tools["app_launcher.py (Apps, Web, Screen, LEDs, Mail)"]
    Bridge --> TTS["Edge-TTS (WordBoundary) / SAPI5 -> PCM"]
    TTS -->|"32-byte synced subtitle chunks"| HW
    Server["server.py (FastAPI + /ws/live)"] <--> Bridge
    Server <--> UI["Desktop App (static/index.html, app.js, styles.css)"]
    Server <--> DB["db.py (SQLite WAL - assistant.db)"]
```

---

## Key Features

### 1. Expressive Hardware & Desktop OLED Eyes ([arduino_voice_bot.ino](arduino_voice_bot/arduino_voice_bot.ino))
- Animated rounded eyes (`Adafruit_SSD1306`) with natural blinking, glancing, sleepy `Zzz`, one-eye `PEEK`, grumpy `DISTURBED` wiggle, listening equalizer bars, thinking brows/dots, `ACTION|` confirmation smiles, and chunked `4`-line live subtitles synced to speech.
- Ultra-lean static C buffers (`806` bytes dynamic RAM / `39%` on ATmega328P) for flicker-free, crash-free Uno performance.

### 2. Switchable Character Personalities & Custom Voices ([personas.py](personas.py))
Starts every launch cleanly on **Main PIPPO**, while letting you switch characters seamlessly via **Desktop UI chips** or **voice/text commands** (e.g. *"Switch to girlfriend mode"*, *"Activate tsundere"*, *"Be my best friend"*, *"Go back to main Pippo"*):

| Character | Personality | Edge-TTS Voice (SAPI5 Fallback) | Desktop UI Theme & OLED Face | Scope |
|---|---|---|---|---|
| **Main PIPPO** (`pippo`) | Original PIPPO (Guest savage / Personal Bot Mode friend with living emotions & boundaries) | `en-US-AnaNeural`, `+12Hz`, `+8%` (`zira`) | User's saved theme (`Cyber`, `Emerald`, `Sunset`, `Sakura`, `Light`) + classic eyes | **Full Personal Bot Mode + Apps/Media/Vision/LEDs** |
| **Girlfriend** (`girlfriend`) | Teen sweetheart, deeply in love & concise | `en-US-JennyNeural`, `+20Hz`, `+4%` (`zira`) | **Blush Pink** + floating CSS hearts + heart OLED eyes | Conversational only |
| **Tsundere** (`tsundere`) | Sharp outside, secretly caring | `en-US-AriaNeural`, `+14Hz`, `+10%` (`zira`) | **Crimson Berry** + angled brows & cheek blush | Conversational only |
| **Best Friend** (`bro`) | Chill, funny, loyal guy bestie | `en-US-AndrewMultilingualNeural`, `-2Hz`, `+6%` (`david`) | **Electric Cobalt** + shades/sunglasses eyes | Conversational only |
| **Mature** (`mature`) | Deep-voiced, calm & grounded adult confidant | `en-US-ChristopherNeural`, `-14Hz`, `-6%` (`david`) | **Champagne Obsidian** + calm half-lidded eyes | Conversational only |
| **Rel. Coach** (`coach`) | Empathetic dating & relationship strategist | `en-US-AndrewNeural`, `0Hz`, `-2%` (`david`) | **Lavender Coral** + warm sparkle OLED eyes | Conversational only |

### 3. Personal Bot Mode Auth & Guest Isolation ([voice_auth.py](voice_auth.py))
- **Guest Mode (default on startup, reset & idle sleep):** Keeps PIPPO's sharp, witty, slightly savage attitude, hides/isolates prior Personal Mode memory, labels chats `GUEST`, and **locks** desktop app/website/media execution. Attempts to enable Personal Bot Mode without the code are rejected in character.
- **Verified Personal Bot Mode (`MASTER_CODE=1234`):** Saying or typing `"1234"` (or `"one two three four"`) masks the code as `[verified]` in UI/DB/OLED logs, unlocks all desktop/device/LED/screen tools, transitions PIPPO to **Personal Bot Mode**, and gently fades the UI into a royal-amber gradient.
- **Voice Termination:** Saying *"Terminate the master mode"* (or *"Switch back to guest mode"*) immediately wipes Personal Mode RAM history, re-locks tools, and returns to Guest mode.

### 4. Standalone Desktop App, Laptop-Only Mode & Windows Automation ([app_launcher.py](app_launcher.py), [launch_app.py](launch_app.py), [laptop_mode.py](laptop_mode.py))
- **Clean Assistant Workspace:** Centered large animated eyes, collapsible ChatGPT-style history sidebar (`☰`), compact chat feed, browser `MediaRecorder` mic button, and `Ctrl+C` terminal teardown.
- **Standalone Laptop-Only Mode (`laptop_mode.py`):** Run `python laptop_mode.py` (or `python laptop_mode.py --cli`) to use PIPPO purely on your laptop without Arduino hardware.
- **Apps, Clock, Sound & Brightness:** Instant Windows launching for Spotify, Chrome, Edge, VS Code, WhatsApp, Calculator, Notepad, File Explorer, Terminal, Settings, Paint, Camera, and **Clock** (`clock_control` for Stopwatch & Timer), plus `device_control` for speaker volume and display brightness.
- **WhatsApp, Email & Site Search:** Read recent WhatsApp Desktop messages (`read_whatsapp_messages`), place WhatsApp voice/video calls (`call_whatsapp`), send emails via SMTP or pre-filled Gmail compose (`send_email`), and search/ask directly inside sites like ChatGPT, Perplexity, YouTube, Google, and GitHub (`search_website`).
- **Screen Vision & Coding Assistant:** Captures your screen on demand when you ask about what you're doing or debugging code—explaining what's wrong without writing code until asked, and only fixing the asked part.
- **4-Color Arduino LED Control (`led_control`):** Supports Green (`D7`), Red (`D8`), Blue (`D9`), and Yellow (`D10`) individually, in combinations, with exclusions (e.g., *"turn on every LED except blue"*), `blink`, and `chase`.
- **Living Emotion Engine ([pippo_life.py](pippo_life.py)):** Tracks PIPPO's dynamic mood, energy, warmth, and personal boundaries so he responds like a living companion rather than a servant.

### 5. Quota-Resilient Multi-Model AI & Synced Speech ([bridge.py](bridge.py))
- **STT:** Groq Whisper (`whisper-large-v3-turbo`) with `"Pippo"` wake-word prompt biasing & `"people"` misrecognition normalization.
- **LLM Chain:** Google Gemini (`gemini-3.5-flash-lite` -> `gemini-flash-latest` -> `gemini-3.5-flash` -> `gemini-3.6-flash`) with automatic Groq failover (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`).
- **TTS:** Microsoft `edge-tts` (`WordBoundary` timing + `ffmpeg` `24 kHz` PCM playback via `sounddevice`) with automatic offline `pyttsx3` SAPI5 fallback.

---

## Hardware Setup

| Component | Wiring / Notes |
|---|---|
| **Controller** | Arduino Uno over USB Serial (`115200` baud, auto-detected) |
| **0.96" OLED (`0x3C`)** | `SDA -> A4`, `SCL -> A5`, `VCC -> 5V/3.3V`, `GND -> GND` (`100 kHz` I2C) |
| **Push-to-Talk Button** | `D2` (`INPUT_PULLUP`) with external `10kΩ` pull-up resistor to `5V` and `100µF` capacitor to `GND` |
| **4-Color Status LEDs** | `D7` (Green), `D8` (Red), `D9` (Blue), `D10` (Yellow) — each via a `220 Ω` resistor to LED Anode (`+`), Cathode (`−`) to `GND` |
| **Audio** | Laptop/Host microphone & speakers (`sounddevice`) |

> **Arduino Libraries Required:** `Wire`, `Adafruit_GFX`, `Adafruit_SSD1306`.

---

## Software Setup

1. **Create/activate a virtual environment & install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   *(Ensure `ffmpeg` is installed on your `PATH` for `edge-tts` neural audio decoding; otherwise PIPPO automatically falls back to offline SAPI5.)*

2. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Set your API keys and optional overrides in `.env`:
   ```env
   GROQ_API_KEY=your_groq_api_key_here
   GEMINI_API_KEY=your_gemini_api_key_here
   MASTER_CODE=1234
   ```
   Optional settings in [.env.example](.env.example) include `ARDUINO_PORT`, `BOT_NAME`, `BOT_FULL_NAME`, `USER_TITLE`, `CREATOR_NAME`, `BOT_PERSONALITY`, `IDLE_TIMEOUT_SECONDS`, `MEMORY_TURNS`, `TTS_ENGINE`, `TTS_VOICE`, `TTS_PITCH`, `TTS_RATE`, `SERVER_HOST`, and `SERVER_PORT`.

3. **Flash the Arduino sketch:**
   Upload [arduino_voice_bot/arduino_voice_bot.ino](arduino_voice_bot/arduino_voice_bot.ino) via Arduino IDE or `arduino-cli` (`arduino:avr:uno`), and close Serial Monitor before starting Python.

---

## Usage

### Launch PIPPO Desktop App (Recommended)
```powershell
python launch_app.py
```
Starts [server.py](server.py) and opens the **PIPPO** dashboard in an isolated Edge/Chrome `--app` window. Pressing `Ctrl+C` cleanly stops the server, puts Arduino to sleep, and closes the desktop window.

### One-Tap Hardware Wake Daemon
```powershell
python pippo_daemon.py --install-startup
```
Adds a silent `pythonw.exe` background listener (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PippoWakeDaemon.vbs`). While idle, PIPPO sleeps (`z Z`) on the OLED; tapping `D2` wakes the desktop app automatically and returns PIPPO to sleep after `IDLE_TIMEOUT_SECONDS` (`240s`). Remove anytime with `python pippo_daemon.py --remove-startup`.

### Run Server or Standalone CLI Directly
```powershell
python server.py                  # FastAPI + Arduino bridge (set RUN_BRIDGE=0 for UI/API only)
python bridge.py                  # Terminal voice bridge only
python bridge.py --list-voices    # Inspect SAPI5 & Edge-TTS voices
python bridge.py --preview-voice  # Preview active TTS voice
python bridge.py --history        # Print last 10 turns from assistant.db
python bridge.py --fresh          # Start without loading previous memory
```

### API & WebSocket Endpoints ([server.py](server.py))
- `GET /api/health` & `GET /api/status` — Health, active persona, Master lock status, port, and models
- `GET /api/settings` & `PATCH /api/settings` — Read/update bot identity & personality
- `GET /api/personas` & `POST /api/persona` — List and switch active character (`pippo`, `girlfriend`, `tsundere`, `bro`, `mature`, `coach`)
- `POST /api/ask` & `POST /api/voice` — Send desktop text or WebM voice recordings
- `GET /api/sessions` & `POST /api/chat/reset` — List chat sessions or start a fresh context (re-locks Master mode)
- `GET /api/turns`, `PATCH /api/turns/{id}`, `DELETE /api/turns/{id}`, `GET /api/export?format=json|csv` — Search, star, tag, annotate, and export SQLite history
- `GET /api/apps`, `POST /api/apps/open`, `POST /api/apps/url`, `POST /api/media/control` — Launcher & hardware media controls
- `POST /api/ui_ready` & `POST /api/shutdown` — Lifecycle synchronization & clean shutdown
- `WS /ws/live` — Live stream for `status`, `subtitle`, `persona`, `owner_verified`, `action`, `turn`, `memory_reset`, `sleep`, and `shutdown`

---

## Project Structure

```text
voice-assistant/
├── arduino_voice_bot/
│   └── arduino_voice_bot.ino   # Uno firmware (OLED animations, 6 persona faces, D2 cooldown)
├── static/
│   ├── index.html              # PIPPO Desktop App UI (Assistant & Apps tabs)
│   ├── styles.css              # 10 UI themes, floating hearts & CSS OLED eye animations
│   └── app.js                  # WebSocket client, character bar, sidebar, mic & search
├── tests/
│   ├── test_milestone1.py      # SQLite CRUD & controller tests
│   ├── test_milestone2.py      # Memory recall, REST API & WebSocket lifecycle tests
│   ├── test_milestone3.py      # Static UI serving, identity settings & launcher tests
│   ├── test_milestone4.py      # Idle sleep & 1-tap wake daemon tests
│   ├── test_app_launcher.py    # App launcher, Master auth, termination & Ctrl+C tests
│   └── test_personas.py        # 6 personas, voice switching, dynamic TTS & tool isolation tests
├── app_launcher.py             # Windows app, website & Win32 media/volume controller
├── bridge.py                   # Serial bridge, STT, Gemini/Groq fallback, TTS & word sync
├── db.py                       # SQLite persistence (WAL mode) & cross-session recall
├── launch_app.py               # Standalone Desktop App window launcher & clean teardown
├── personas.py                 # Switchable character definitions, voices, themes & commands
├── pippo_daemon.py             # Background D2 1-tap wake daemon & Windows Startup helper
├── server.py                   # FastAPI + WebSocket backend
├── voice_auth.py               # Secret-code masking, Master unlock/termination matchers
├── requirements.txt            # Python dependencies
├── .env.example                # Configuration template
└── .gitignore
```

---

## Running Tests & Verification

```powershell
python -m unittest discover -s tests -v
node --check static/app.js
```
