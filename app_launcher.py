import ctypes
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from typing import Any

# Win32 virtual-key constants for instant zero-lag media/volume keys
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_KEYUP = 0x0002

# Verified Windows launch definitions (URI, UWP AUMID, or standard executable)
APP_CATALOG: dict[str, dict[str, Any]] = {
    "spotify": {
        "label": "Spotify",
        "icon": "♫",
        "category": "media",
        "uri": "spotify:",
        "aumid": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
        "process_names": ["Spotify.exe"],
        "aliases": ["spotify", "spotify app", "music"],
    },
    "chrome": {
        "label": "Google Chrome",
        "icon": "🌐",
        "category": "browser",
        "exe": "chrome.exe",
        "aumid": "Chrome",
        "process_names": ["chrome.exe"],
        "aliases": ["chrome", "google chrome", "browser"],
    },
    "edge": {
        "label": "Microsoft Edge",
        "icon": "🧭",
        "category": "browser",
        "exe": "msedge.exe",
        "aumid": "MSEdge",
        "process_names": ["msedge.exe"],
        "aliases": ["edge", "microsoft edge", "msedge"],
    },
    "vscode": {
        "label": "VS Code",
        "icon": "💻",
        "category": "dev",
        "exe": "code.exe",
        "aumid": "Microsoft.VisualStudioCode",
        "process_names": ["Code.exe"],
        "aliases": ["vscode", "vs code", "visual studio code", "code"],
    },
    "whatsapp": {
        "label": "WhatsApp",
        "icon": "💬",
        "category": "social",
        "uri": "whatsapp:",
        "aumid": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
        "process_names": ["WhatsApp.exe", "WhatsApp.Root.exe"],
        "aliases": ["whatsapp", "whats app"],
    },
    "calculator": {
        "label": "Calculator",
        "icon": "🧮",
        "category": "utility",
        "exe": "calc.exe",
        "process_names": ["CalculatorApp.exe", "calc.exe"],
        "aliases": ["calculator", "calc"],
    },
    "notepad": {
        "label": "Notepad",
        "icon": "📝",
        "category": "utility",
        "exe": "notepad.exe",
        "process_names": ["notepad.exe"],
        "aliases": ["notepad", "notes", "text editor"],
    },
    "explorer": {
        "label": "File Explorer",
        "icon": "📁",
        "category": "utility",
        "exe": "explorer.exe",
        "aliases": ["explorer", "file explorer", "files", "my computer"],
    },
    "terminal": {
        "label": "Terminal",
        "icon": "⌨",
        "category": "dev",
        "exe": "wt.exe",
        "fallback_exe": "powershell.exe",
        "process_names": ["WindowsTerminal.exe"],
        "aliases": ["terminal", "powershell", "cmd", "command prompt", "shell"],
    },
    "settings": {
        "label": "Windows Settings",
        "icon": "⚙",
        "category": "system",
        "uri": "ms-settings:",
        "process_names": ["SystemSettings.exe"],
        "aliases": ["settings", "windows settings", "control panel"],
    },
    "paint": {
        "label": "Paint",
        "icon": "🎨",
        "category": "utility",
        "exe": "mspaint.exe",
        "process_names": ["mspaint.exe"],
        "aliases": ["paint", "mspaint"],
    },
    "camera": {
        "label": "Camera",
        "icon": "📷",
        "category": "utility",
        "uri": "microsoft.windows.camera:",
        "process_names": ["WindowsCamera.exe"],
        "aliases": ["camera", "webcam"],
    },
    "clock": {
        "label": "Clock",
        "icon": "⏱",
        "category": "utility",
        "uri": "ms-clock:",
        "aumid": "Microsoft.WindowsAlarms_8wekyb3d8bbwe!App",
        "process_names": ["Time.exe"],
        "aliases": ["clock", "alarms", "timer", "stopwatch", "windows clock"],
    },
}

WEBSITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "reddit": "https://www.reddit.com",
}

_MEDIA_VK_MAP: dict[str, tuple[int, str]] = {
    "play_pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled play/pause"),
    "pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled pause"),
    "resume": (_VK_MEDIA_PLAY_PAUSE, "Toggled play"),
    "play": (_VK_MEDIA_PLAY_PAUSE, "Toggled play"),
    "next": (_VK_MEDIA_NEXT_TRACK, "Skipped track"),
    "skip": (_VK_MEDIA_NEXT_TRACK, "Skipped track"),
    "previous": (_VK_MEDIA_PREV_TRACK, "Previous track"),
    "prev": (_VK_MEDIA_PREV_TRACK, "Previous track"),
    "volume_up": (_VK_VOLUME_UP, "Volume up"),
    "volume_down": (_VK_VOLUME_DOWN, "Volume down"),
    "mute": (_VK_VOLUME_MUTE, "Toggled mute"),
}

APP_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "open_app",
        "description": (
            "Open a desktop application on the user's Windows laptop (such as Spotify, "
            "Google Chrome, Microsoft Edge, VS Code, WhatsApp, Calculator, Notepad, "
            "File Explorer, Terminal, Settings, Paint, Camera, or Clock)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {
                    "type": "string",
                    "description": "Friendly name of the app to open, e.g. 'spotify', 'chrome', 'vscode', 'whatsapp', 'calculator'.",
                },
            },
            "required": ["app_name"],
        },
    },
    {
        "name": "open_website",
        "description": (
            "Open a website URL or run a web/YouTube search in the user's default browser."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "Site name (e.g. 'youtube', 'github', 'gmail'), full https:// URL, or search query.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["url", "google", "youtube"],
                    "description": "Use 'url' for a known site or URL, 'google' for web search, or 'youtube' for YouTube search.",
                },
            },
            "required": ["target"],
        },
    },
    {
        "name": "media_control",
        "description": (
            "Send an instant Windows media or volume key (play_pause, next, previous, "
            "volume_up, volume_down, or mute)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"],
                    "description": "Media or volume action to trigger.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "close_app",
        "description": "Close a running desktop application on Windows (e.g. Spotify, Chrome, Notepad, WhatsApp, Calculator, VS Code, Paint).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {
                    "type": "string",
                    "description": "Friendly name of the app to close, e.g. 'chrome', 'spotify', 'notepad', 'whatsapp'.",
                },
            },
            "required": ["app_name"],
        },
    },
    {
        "name": "create_folder",
        "description": "Create a new folder on the user's Windows computer (e.g. Desktop, Documents, Downloads, or workspace).",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Folder name (or relative sub-path like 'Projects/AI') to create.",
                },
                "location": {
                    "type": "string",
                    "description": "Base location: 'desktop', 'documents', 'downloads', 'pictures', 'music', 'workspace', or an existing directory path.",
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "send_whatsapp_message",
        "description": "Send a text message via WhatsApp Desktop to a contact name or phone number.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {
                    "type": "string",
                    "description": "Recipient contact name (e.g. 'Mom', 'Rahul') or phone number with country code (e.g. '+919876543210').",
                },
                "message": {
                    "type": "string",
                    "description": "Text message body to send on WhatsApp.",
                },
            },
            "required": ["contact", "message"],
        },
    },
    {
        "name": "get_system_info",
        "description": "Check live system status including current time/date, RAM usage, free disk space, and battery level.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "create_note",
        "description": "Save a quick text note file on the user's Desktop/Notes folder.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Short title for the note file.",
                },
                "content": {
                    "type": "string",
                    "description": "Note body text to save.",
                },
            },
            "required": ["title", "content"],
        },
    },
    {
        "name": "take_screenshot",
        "description": "Capture a screenshot of the current Windows screen and save it to Pictures/Screenshots.",
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Optional filename without extension.",
                },
            },
        },
    },
    {
        "name": "system_control",
        "description": "Perform quick Jarvis Windows control actions: lock_screen, show_desktop, minimize_all, or task_manager.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["lock_screen", "show_desktop", "minimize_all", "task_manager"],
                    "description": "System action to execute.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "device_control",
        "description": "Control laptop speaker volume or screen brightness (up, down, set percentage 0-100, or mute).",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "enum": ["volume", "brightness"],
                    "description": "Whether to adjust 'volume' (sound) or 'brightness' (display).",
                },
                "action": {
                    "type": "string",
                    "enum": ["up", "down", "set", "mute"],
                    "description": "Action to perform: 'up', 'down', 'set' (to exact level), or 'mute' (volume only).",
                },
                "value": {
                    "type": "integer",
                    "description": "Optional percentage (0-100 for 'set', or step amount like 10 or 20 for 'up'/'down').",
                },
            },
            "required": ["target", "action"],
        },
    },
    {
        "name": "clock_control",
        "description": "Open Windows Clock app and control the Stopwatch or Timer (open, start, pause, reset).",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["stopwatch", "timer", "alarm"],
                    "description": "Clock tab to open/control: 'stopwatch', 'timer', or 'alarm'.",
                },
                "action": {
                    "type": "string",
                    "enum": ["open", "start", "pause", "reset"],
                    "description": "Action to perform on the Stopwatch or Timer.",
                },
            },
            "required": ["mode"],
        },
    },
    {
        "name": "search_website",
        "description": "Open a specific website and search or ask a question inside it (e.g., ask a question in ChatGPT, Perplexity, YouTube, Google, GitHub, Reddit, Wikipedia, Amazon).",
        "parameters": {
            "type": "object",
            "properties": {
                "site": {
                    "type": "string",
                    "description": "Site name or domain (e.g. 'chatgpt', 'perplexity', 'youtube', 'google', 'github', 'wikipedia', 'amazon', 'reddit').",
                },
                "query": {
                    "type": "string",
                    "description": "Search query or question to submit inside that site.",
                },
            },
            "required": ["site", "query"],
        },
    },
    {
        "name": "read_whatsapp_messages",
        "description": "Read the latest visible text messages from a WhatsApp Desktop chat.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {
                    "type": "string",
                    "description": "Optional contact name to open first; if omitted, reads the currently open WhatsApp chat.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of recent messages to return (default 8).",
                },
            },
        },
    },
    {
        "name": "call_whatsapp",
        "description": "Start a voice or video call on WhatsApp Desktop with a contact.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {
                    "type": "string",
                    "description": "Contact name or phone number to call on WhatsApp.",
                },
                "video": {
                    "type": "boolean",
                    "description": "True for video call, False (default) for voice call.",
                },
            },
            "required": ["contact"],
        },
    },
    {
        "name": "send_email",
        "description": "Compose and send an email (via configured SMTP, or opens pre-filled Gmail/Mail composer if SMTP is not configured).",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {
                    "type": "string",
                    "description": "Recipient email address.",
                },
                "subject": {
                    "type": "string",
                    "description": "Email subject line.",
                },
                "body": {
                    "type": "string",
                    "description": "Email message body.",
                },
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "led_control",
        "description": (
            "Control the 4 color LEDs on the Arduino: Green (D7 / 1), Red (D8 / 2), Blue (D9 / 3), Yellow (D10 / 4). "
            "When turning ON or BLINKING specific colors (or 'all' with 'exclude'), ONLY the selected colors light up and others turn off."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "enum": ["on", "off", "toggle", "blink", "chase"],
                    "description": "Desired LED action: 'on', 'off', 'toggle', 'blink', or 'chase'.",
                },
                "leds": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of colors or numbers to control: 'green', 'red', 'blue', 'yellow', '1', '2', '3', '4', or 'all'.",
                },
                "exclude": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of colors or numbers to exclude (turn off) when using 'all' or combinations, e.g. ['blue'] for 'every led except blue'.",
                },
            },
            "required": ["state"],
        },
    },
    {
        "name": "set_emotion",
        "description": "Manually set the active character's emotion and OLED facial expression (happy, sad, tired, angry, jealous, playful, bored, shy, neutral).",
        "parameters": {
            "type": "object",
            "properties": {
                "emotion": {
                    "type": "string",
                    "enum": ["neutral", "happy", "sad", "tired", "angry", "jealous", "playful", "bored", "shy"],
                    "description": "Target emotion to display on the OLED and adopt in conversation.",
                },
            },
            "required": ["emotion"],
        },
    },
]


def _send_vk(vk_code: int) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, 0)


def resolve_app_key(app_name: str) -> str | None:
    clean = " ".join(app_name.strip().lower().split())
    if not clean:
        return None
    if clean in APP_CATALOG:
        return clean
    for key, spec in APP_CATALOG.items():
        aliases = [spec["label"].lower(), *(a.lower() for a in spec.get("aliases", []))]
        if clean in aliases:
            return key
    for key, spec in APP_CATALOG.items():
        if any(alias in clean or clean in alias for alias in spec.get("aliases", [])):
            return key
    return None


def list_catalog_apps() -> list[dict[str, str]]:
    return [
        {
            "key": key,
            "label": str(spec["label"]),
            "icon": str(spec["icon"]),
            "category": str(spec["category"]),
        }
        for key, spec in APP_CATALOG.items()
    ]


def _launch_windows_target(spec: dict[str, Any]) -> None:
    if sys.platform != "win32":
        raise RuntimeError("App launching is only implemented for Windows.")

    uri = spec.get("uri")
    if uri:
        try:
            os.startfile(uri)
            return
        except OSError:
            pass

    exe = spec.get("exe")
    if exe:
        found = shutil.which(exe)
        if found:
            subprocess.Popen([found], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            return
        try:
            os.startfile(exe)
            return
        except OSError:
            pass

    aumid = spec.get("aumid")
    if aumid:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{aumid}"])
        return

    fallback_exe = spec.get("fallback_exe")
    if fallback_exe:
        os.startfile(fallback_exe)
        return

    raise RuntimeError(f"Could not locate executable or URI for {spec['label']}.")


def open_app(app_name: str) -> dict[str, Any]:
    key = resolve_app_key(app_name)
    if key is None:
        available = ", ".join(spec["label"] for spec in APP_CATALOG.values())
        return {
            "ok": False,
            "action": "open_app",
            "app_name": app_name,
            "oled_text": f"Unknown: {app_name[:12]}",
            "summary": f"I don't know how to open '{app_name}' yet. Supported apps: {available}.",
        }

    spec = APP_CATALOG[key]
    try:
        _launch_windows_target(spec)
    except Exception as exc:
        return {
            "ok": False,
            "action": "open_app",
            "app_key": key,
            "oled_text": f"Failed: {spec['label']}",
            "summary": f"Could not open {spec['label']}: {exc}",
        }

    return {
        "ok": True,
        "action": "open_app",
        "app_key": key,
        "label": spec["label"],
        "oled_text": f"Opened {spec['label']}",
        "summary": f"Opened {spec['label']}.",
    }


def open_website(target: str, kind: str = "url") -> dict[str, Any]:
    clean = target.strip()
    if not clean:
        return {
            "ok": False,
            "action": "open_website",
            "oled_text": "Empty target",
            "summary": "No website or search query provided.",
        }

    mode = (kind or "url").strip().lower()
    lowered = clean.lower()

    if mode == "youtube":
        url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": clean})
        oled_label = "Opened YouTube"
        summary = f"Searching YouTube for '{clean}'."
    elif mode == "google":
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": clean})
        oled_label = "Google search"
        summary = f"Searching Google for '{clean}'."
    elif lowered in WEBSITE_SHORTCUTS:
        url = WEBSITE_SHORTCUTS[lowered]
        oled_label = f"Opened {clean.title()}"
        summary = f"Opened {clean.title()}."
    elif lowered.startswith(("https://", "http://")):
        url = clean
        host = urllib.parse.urlparse(url).netloc or "website"
        oled_label = f"Opened {host}"
        summary = f"Opened {url}."
    elif "." in clean and " " not in clean:
        url = f"https://{clean}"
        oled_label = f"Opened {clean}"
        summary = f"Opened {url}."
    else:
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": clean})
        oled_label = "Google search"
        summary = f"Searching Google for '{clean}'."

    webbrowser.open(url)
    return {
        "ok": True,
        "action": "open_website",
        "url": url,
        "oled_text": oled_label[:36],
        "summary": summary,
    }


def media_control(action: str) -> dict[str, Any]:
    clean = action.strip().lower()
    entry = _MEDIA_VK_MAP.get(clean)
    if entry is None:
        return {
            "ok": False,
            "action": "media_control",
            "oled_text": f"Unknown: {clean[:10]}",
            "summary": f"Unsupported media control '{action}'.",
        }
    vk_code, label = entry
    _send_vk(vk_code)
    return {
        "ok": True,
        "action": "media_control",
        "command": clean,
        "oled_text": label,
        "summary": f"{label}.",
    }


def _send_combo(*vk_codes: int) -> None:
    if sys.platform != "win32" or not vk_codes:
        return
    user32 = ctypes.windll.user32
    for code in vk_codes:
        user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.015)
    for code in reversed(vk_codes):
        user32.keybd_event(code, 0, _KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)


def _set_clipboard_text(text: str) -> None:
    if sys.platform != "win32":
        return
    subprocess.run(
        ["clip.exe"],
        input=text.encode("utf-16-le"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=3.0,
    )


_PROTECTED_PROCESSES = {"explorer.exe", "csrss.exe", "wininit.exe", "lsass.exe", "services.exe", "smss.exe"}


def close_app(app_name: str) -> dict[str, Any]:
    if sys.platform != "win32":
        return {
            "ok": False,
            "action": "close_app",
            "oled_text": "Unsupported OS",
            "summary": "Closing desktop apps is only supported on Windows.",
        }
    clean = " ".join(app_name.strip().lower().split())
    if not clean:
        return {
            "ok": False,
            "action": "close_app",
            "oled_text": "No app name",
            "summary": "Tell me which app to close.",
        }

    key = resolve_app_key(clean)
    if key is not None:
        spec = APP_CATALOG[key]
        label = str(spec["label"])
        candidates = list(spec.get("process_names") or ([] if not spec.get("exe") else [spec["exe"]]))
    else:
        exe_name = clean if clean.endswith(".exe") else f"{clean}.exe"
        label = app_name.strip()
        candidates = [exe_name]

    candidates = [c for c in candidates if c.lower() not in _PROTECTED_PROCESSES]
    if not candidates:
        return {
            "ok": False,
            "action": "close_app",
            "oled_text": "Protected app",
            "summary": f"{label} is a core Windows process and will not be force-closed.",
        }

    closed_any = False
    for proc_name in candidates:
        res = subprocess.run(
            ["taskkill", "/IM", proc_name, "/F", "/T"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=5.0,
        )
        if res.returncode == 0:
            closed_any = True

    if not closed_any:
        return {
            "ok": False,
            "action": "close_app",
            "oled_text": f"Not running",
            "summary": f"{label} does not appear to be running right now.",
        }
    return {
        "ok": True,
        "action": "close_app",
        "label": label,
        "oled_text": f"Closed {label}"[:36],
        "summary": f"Closed {label}.",
    }


def _resolve_base_location(location: str) -> Path:
    home = Path.home()
    loc = (location or "desktop").strip().lower()
    mapping = {
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "docs": home / "Documents",
        "downloads": home / "Downloads",
        "pictures": home / "Pictures",
        "music": home / "Music",
        "home": home,
        "workspace": Path(__file__).resolve().parent,
        "project": Path(__file__).resolve().parent,
    }
    if loc in mapping:
        return mapping[loc]
    candidate = Path(location.strip()).expanduser()
    if candidate.is_absolute() and candidate.exists() and candidate.is_dir():
        return candidate
    return home / "Desktop"


def create_folder(name: str, location: str = "desktop") -> dict[str, Any]:
    raw_name = (name or "").strip().strip("/\\")
    if not raw_name or ".." in Path(raw_name).parts:
        return {
            "ok": False,
            "action": "create_folder",
            "oled_text": "Invalid folder",
            "summary": "Please provide a valid folder name.",
        }
    cleaned_parts = [re.sub(r'[<>:"|?*]', "", p).strip() for p in Path(raw_name).parts if p.strip()]
    if not cleaned_parts:
        return {
            "ok": False,
            "action": "create_folder",
            "oled_text": "Invalid folder",
            "summary": "Folder name contained only invalid characters.",
        }

    base_dir = _resolve_base_location(location)
    target = base_dir.joinpath(*cleaned_parts)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {
            "ok": False,
            "action": "create_folder",
            "oled_text": "Folder failed",
            "summary": f"Could not create folder '{raw_name}': {exc}",
        }
    return {
        "ok": True,
        "action": "create_folder",
        "path": str(target),
        "oled_text": f"Folder: {target.name[:24]}",
        "summary": f"Created folder '{target.name}' at {target.parent}.",
    }


def _send_whatsapp_desktop_automation(contact: str, message: str) -> None:
    """Focus WhatsApp Desktop, search contact, and send message via clipboard + keystrokes."""
    if sys.platform != "win32":
        raise RuntimeError("WhatsApp desktop automation is only supported on Windows.")
    digits = re.sub(r"\D", "", contact)
    is_phone = len(digits) >= 7 and not any(ch.isalpha() for ch in contact)

    if is_phone:
        uri = f"whatsapp://send?phone={digits}&text={urllib.parse.quote(message)}"
        os.startfile(uri)
        time.sleep(1.8)
        _send_vk(0x0D)  # VK_RETURN
        return

    open_res = open_app("whatsapp")
    if not open_res.get("ok"):
        raise RuntimeError(open_res.get("summary") or "Could not open WhatsApp.")

    time.sleep(1.5)
    _set_clipboard_text(contact)
    _send_combo(0x11, 0x46)  # Ctrl+F (WhatsApp search bar)
    time.sleep(0.3)
    _send_combo(0x11, 0x41)  # Ctrl+A
    _send_combo(0x11, 0x56)  # Ctrl+V (paste contact name)
    time.sleep(0.8)
    _send_vk(0x28)  # VK_DOWN (select first matching chat)
    time.sleep(0.15)
    _send_vk(0x0D)  # VK_RETURN (open chat)
    time.sleep(0.35)
    _set_clipboard_text(message)
    _send_combo(0x11, 0x56)  # Ctrl+V (paste message)
    time.sleep(0.2)
    _send_vk(0x0D)  # VK_RETURN (send message)


def send_whatsapp_message(contact: str, message: str) -> dict[str, Any]:
    clean_contact = (contact or "").strip()
    clean_msg = (message or "").strip()
    if not clean_contact or not clean_msg:
        return {
            "ok": False,
            "action": "send_whatsapp_message",
            "oled_text": "Missing info",
            "summary": "Both contact name/number and message text are required to send a WhatsApp message.",
        }
    try:
        _send_whatsapp_desktop_automation(clean_contact, clean_msg)
    except Exception as exc:
        return {
            "ok": False,
            "action": "send_whatsapp_message",
            "contact": clean_contact,
            "oled_text": "WhatsApp failed",
            "summary": f"Could not send WhatsApp message to {clean_contact}: {exc}",
        }
    return {
        "ok": True,
        "action": "send_whatsapp_message",
        "contact": clean_contact,
        "message": clean_msg,
        "oled_text": f"Sent to {clean_contact[:20]}",
        "summary": f"Sent WhatsApp message to {clean_contact}: '{clean_msg}'.",
    }


def get_system_info() -> dict[str, Any]:
    now_str = datetime.now().strftime("%I:%M %p, %A %b %d, %Y").lstrip("0")
    disk = shutil.disk_usage(str(Path.home().anchor or "C:\\"))
    free_gb = round(disk.free / (1024 ** 3), 1)
    total_gb = round(disk.total / (1024 ** 3), 1)

    ram_info = ""
    battery_info = ""
    if sys.platform == "win32":
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        class _SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_ram = round(mem.ullTotalPhys / (1024 ** 3), 1)
            ram_info = f"RAM {mem.dwMemoryLoad}% used ({total_ram} GB total)"

        pwr = _SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
            pct = int(pwr.BatteryLifePercent)
            if 0 <= pct <= 100:
                plugged = "charging" if pwr.ACLineStatus == 1 else "on battery"
                battery_info = f"Battery {pct}% ({plugged})"

    parts = [f"Time is {now_str}"]
    if battery_info:
        parts.append(battery_info)
    if ram_info:
        parts.append(ram_info)
    parts.append(f"Disk {free_gb} GB free of {total_gb} GB")

    return {
        "ok": True,
        "action": "get_system_info",
        "oled_text": datetime.now().strftime("%I:%M %p").lstrip("0"),
        "summary": ". ".join(parts) + ".",
    }


def create_note(title: str, content: str) -> dict[str, Any]:
    clean_title = re.sub(r'[<>:"/\\|?*]', "", (title or "").strip()) or "pippo_note"
    clean_body = (content or "").strip()
    if not clean_body:
        return {
            "ok": False,
            "action": "create_note",
            "oled_text": "Empty note",
            "summary": "Note content cannot be empty.",
        }
    notes_dir = Path.home() / "Desktop" / "PIPPO Notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    file_path = notes_dir / f"{clean_title[:60]}.txt"
    file_path.write_text(clean_body, encoding="utf-8")
    return {
        "ok": True,
        "action": "create_note",
        "path": str(file_path),
        "oled_text": f"Saved {file_path.stem[:18]}",
        "summary": f"Saved note '{file_path.name}' in {notes_dir}.",
    }


def take_screenshot(filename: str = "") -> dict[str, Any]:
    if sys.platform != "win32":
        return {
            "ok": False,
            "action": "take_screenshot",
            "oled_text": "Unsupported OS",
            "summary": "Screenshots are only supported on Windows.",
        }
    shots_dir = Path.home() / "Pictures" / "Screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[<>:"/\\|?*]', "", (filename or "").strip())
    if not stem:
        stem = f"pippo_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    out_path = shots_dir / f"{stem}.png"
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
        f"$bmp.Save('{str(out_path)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=8.0,
    )
    if res.returncode != 0 or not out_path.is_file():
        return {
            "ok": False,
            "action": "take_screenshot",
            "oled_text": "Shot failed",
            "summary": "Could not capture screenshot.",
        }
    return {
        "ok": True,
        "action": "take_screenshot",
        "path": str(out_path),
        "oled_text": "Saved screenshot",
        "summary": f"Saved screenshot to {out_path}.",
    }


def system_control(action: str) -> dict[str, Any]:
    clean = (action or "").strip().lower()
    if sys.platform != "win32":
        return {
            "ok": False,
            "action": "system_control",
            "oled_text": "Unsupported OS",
            "summary": "System control is only supported on Windows.",
        }
    if clean == "lock_screen":
        ctypes.windll.user32.LockWorkStation()
        return {"ok": True, "action": "system_control", "oled_text": "Screen locked", "summary": "Locked the screen."}
    if clean == "show_desktop":
        _send_combo(0x5B, 0x44)  # Win+D
        return {"ok": True, "action": "system_control", "oled_text": "Show desktop", "summary": "Toggled desktop view."}
    if clean == "minimize_all":
        _send_combo(0x5B, 0x4D)  # Win+M
        return {"ok": True, "action": "system_control", "oled_text": "Minimized all", "summary": "Minimized all windows."}
    if clean == "task_manager":
        _send_combo(0x11, 0x10, 0x1B)  # Ctrl+Shift+Esc
        return {"ok": True, "action": "system_control", "oled_text": "Task Manager", "summary": "Opened Task Manager."}
    return {
        "ok": False,
        "action": "system_control",
        "oled_text": "Unknown cmd",
        "summary": f"Unsupported system control action '{action}'.",
    }


def capture_screen_png_bytes() -> bytes | None:
    """Capture the primary/virtual Windows screen and return raw PNG bytes for vision models."""
    if sys.platform != "win32":
        return None
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
        "$ms = New-Object System.IO.MemoryStream; "
        "$bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose(); "
        "[Convert]::ToBase64String($ms.ToArray()); $ms.Dispose()"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=8.0,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        import base64
        return base64.b64decode(res.stdout.strip())
    except Exception:
        return None


def _run_ps(script: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def device_control(
    target: str,
    action: str,
    value: int | None = None,
) -> dict[str, Any]:
    """Adjust Windows speaker volume or display brightness."""
    clean_target = (target or "").strip().lower()
    clean_action = (action or "").strip().lower()
    if sys.platform != "win32":
        return {
            "ok": False,
            "action": "device_control",
            "oled_text": "Unsupported OS",
            "summary": "Device volume/brightness control is only supported on Windows.",
        }

    if clean_target == "volume":
        if clean_action == "mute":
            _send_vk(_VK_VOLUME_MUTE)
            return {"ok": True, "action": "device_control", "oled_text": "Volume muted", "summary": "Toggled speaker mute."}
        if clean_action in {"up", "down"}:
            step = max(2, min(100, int(value) if value is not None else 10))
            taps = max(1, round(step / 2))
            vk = _VK_VOLUME_UP if clean_action == "up" else _VK_VOLUME_DOWN
            for _ in range(taps):
                _send_vk(vk)
                time.sleep(0.02)
            label = f"Volume {'up' if clean_action == 'up' else 'down'}"
            return {"ok": True, "action": "device_control", "oled_text": label, "summary": f"Turned volume {clean_action} by ~{taps * 2}%."}
        if clean_action == "set":
            pct = max(0, min(100, int(value if value is not None else 50)))
            ps = (
                "$code = @'\n"
                "using System; using System.Runtime.InteropServices;\n"
                "[Guid(\"5CDF2C82-841E-4546-9722-0CF74078229A\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
                "interface IAudioEndpointVolume {\n"
                "  int f0(); int f1(); int f2(); int f3();\n"
                "  int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);\n"
                "}\n"
                "[Guid(\"D666063F-1587-4E43-81F1-B948E807363F\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
                "interface IMMDevice { int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface); }\n"
                "[Guid(\"A95664D2-9614-4F35-A746-DE8DB63617E6\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
                "interface IMMDeviceEnumerator { int f0(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice); }\n"
                "[ComImport, Guid(\"BCDE0395-E52F-467C-8E3D-C4579291692E\")] class MMDeviceEnumerator {}\n"
                "public class Vol {\n"
                "  public static void Set(float level) {\n"
                "    var en = (IMMDeviceEnumerator)(new MMDeviceEnumerator());\n"
                "    IMMDevice dev; en.GetDefaultAudioEndpoint(0, 1, out dev);\n"
                "    var g = typeof(IAudioEndpointVolume).GUID; object obj;\n"
                "    dev.Activate(ref g, 23, IntPtr.Zero, out obj);\n"
                "    ((IAudioEndpointVolume)obj).SetMasterVolumeLevelScalar(level, Guid.Empty);\n"
                "  }\n"
                "}\n"
                "'@; Add-Type -TypeDefinition $code; "
                f"[Vol]::Set({pct / 100.0:.2f})"
            )
            res = _run_ps(ps, timeout=8.0)
            if res.returncode == 0:
                return {"ok": True, "action": "device_control", "oled_text": f"Volume {pct}%", "summary": f"Set speaker volume to {pct}%."}
            return {"ok": False, "action": "device_control", "oled_text": "Vol failed", "summary": f"Could not set volume: {res.stderr.strip()}"}

    if clean_target == "brightness":
        if clean_action == "set":
            pct = max(0, min(100, int(value if value is not None else 50)))
            ps = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {pct})"
            res = _run_ps(ps, timeout=8.0)
            if res.returncode == 0:
                return {"ok": True, "action": "device_control", "oled_text": f"Bright {pct}%", "summary": f"Set screen brightness to {pct}%."}
            return {"ok": False, "action": "device_control", "oled_text": "Bright failed", "summary": f"Could not set brightness: {res.stderr.strip()}"}
        if clean_action in {"up", "down"}:
            step = max(5, min(100, int(value) if value is not None else 15))
            delta = step if clean_action == "up" else -step
            ps = (
                "$cur = (Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness; "
                "if ($null -eq $cur) { exit 2 }; "
                f"$next = [Math]::Max(0, [Math]::Min(100, [int]$cur + ({delta}))); "
                "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods | Select-Object -First 1).WmiSetBrightness(1, $next); "
                "Write-Output $next"
            )
            res = _run_ps(ps, timeout=8.0)
            if res.returncode == 0:
                new_val = res.stdout.strip() or "?"
                return {"ok": True, "action": "device_control", "oled_text": f"Bright {new_val}%", "summary": f"Adjusted screen brightness {clean_action} to {new_val}%."}
            return {"ok": False, "action": "device_control", "oled_text": "Bright failed", "summary": "Could not adjust screen brightness on this display."}

    return {"ok": False, "action": "device_control", "oled_text": "Invalid cmd", "summary": f"Unsupported device control: {target} {action}."}


def clock_control(mode: str, action: str = "open") -> dict[str, Any]:
    """Open Windows Clock and control Stopwatch, Timer, or Alarm via UI Automation."""
    clean_mode = (mode or "stopwatch").strip().lower()
    clean_action = (action or "open").strip().lower()
    if sys.platform != "win32":
        return {"ok": False, "action": "clock_control", "oled_text": "Unsupported OS", "summary": "Clock app control is only supported on Windows."}

    open_res = open_app("clock")
    if not open_res.get("ok"):
        return open_res

    time.sleep(1.1)
    tab_name = {"stopwatch": "Stopwatch", "timer": "Timer", "alarm": "Alarm"}.get(clean_mode, "Stopwatch")
    ps_action_block = ""
    if clean_action in {"start", "pause", "reset"}:
        kws = {"start": "'Start','Resume'", "pause": "'Pause','Stop'", "reset": "'Reset'"}[clean_action]
        ps_action_block = (
            "Start-Sleep -Milliseconds 350; "
            f"$kws = @({kws}); "
            "$btns = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
            "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))); "
            "foreach ($b in $btns) { "
            "  $n = $b.Current.Name; "
            "  foreach ($k in $kws) { "
            "    if ($n -like \"*$k*\") { "
            "      try { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output \"INVOKED:$n\"; exit 0 } catch {} "
            "    } "
            "  } "
            "}"
        )

    ps = (
        "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
        "$root = [System.Windows.Automation.AutomationElement]::RootElement; "
        "$win = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, "
        "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, 'Clock'))); "
        "if ($null -eq $win) { exit 2 }; "
        f"$nav = $win.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, '{tab_name}'))); "
        "if ($null -ne $nav) { "
        "  try { $nav.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch { "
        "    try { $nav.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() } catch {} "
        "  } "
        "} "
        f"{ps_action_block}"
    )
    res = _run_ps(ps, timeout=10.0)
    if res.returncode != 0:
        return {"ok": True, "action": "clock_control", "oled_text": f"Clock: {tab_name}", "summary": f"Opened Windows Clock ({tab_name})."}
    return {
        "ok": True,
        "action": "clock_control",
        "oled_text": f"{tab_name} {clean_action}"[:20],
        "summary": f"Clock {tab_name}: {clean_action} executed.",
    }


def search_website(site: str, query: str) -> dict[str, Any]:
    """Open a site and submit a search query or question inside it."""
    clean_site = (site or "").strip().lower()
    clean_query = (query or "").strip()
    if not clean_site or not clean_query:
        return {"ok": False, "action": "search_website", "oled_text": "Missing info", "summary": "Both site and query are required."}

    q = urllib.parse.quote_plus(clean_query)
    q_raw = urllib.parse.quote(clean_query)
    url_templates = {
        "chatgpt": f"https://chatgpt.com/?q={q_raw}",
        "perplexity": f"https://www.perplexity.ai/search?q={q}",
        "claude": f"https://claude.ai/new?q={q_raw}",
        "youtube": f"https://www.youtube.com/results?search_query={q}",
        "google": f"https://www.google.com/search?q={q}",
        "github": f"https://github.com/search?q={q}",
        "reddit": f"https://www.reddit.com/search/?q={q}",
        "wikipedia": f"https://en.wikipedia.org/wiki/Special:Search?search={q}",
        "amazon": f"https://www.amazon.in/s?k={q}",
        "stackoverflow": f"https://stackoverflow.com/search?q={q}",
        "bing": f"https://www.bing.com/search?q={q}",
        "duckduckgo": f"https://duckduckgo.com/?q={q}",
    }
    url = None
    for key, tmpl in url_templates.items():
        if key in clean_site:
            url = tmpl
            break

    if url is not None:
        webbrowser.open(url, new=2)
        return {
            "ok": True,
            "action": "search_website",
            "url": url,
            "oled_text": f"Search {clean_site[:12]}",
            "summary": f"Opened {clean_site} with your query: '{clean_query}'.",
        }

    # Generic fallback: open the site, wait, press '/' to focus search, paste & Enter
    base_url = clean_site if clean_site.startswith(("http://", "https://")) else f"https://{clean_site}"
    if "." not in base_url:
        base_url = f"https://www.{clean_site}.com"
    webbrowser.open(base_url, new=2)
    if sys.platform == "win32":
        time.sleep(2.2)
        _send_vk(0xBF)  # '/' shortcut used by most sites for search
        time.sleep(0.2)
        _set_clipboard_text(clean_query)
        _send_combo(0x11, 0x56)  # Ctrl+V
        time.sleep(0.15)
        _send_vk(0x0D)  # Enter
    return {
        "ok": True,
        "action": "search_website",
        "url": base_url,
        "oled_text": f"Search {clean_site[:12]}",
        "summary": f"Opened {base_url} and searched for '{clean_query}'.",
    }


def _focus_whatsapp_chat(contact: str) -> None:
    open_res = open_app("whatsapp")
    if not open_res.get("ok"):
        raise RuntimeError(open_res.get("summary") or "Could not open WhatsApp.")
    time.sleep(1.4)
    if contact:
        _set_clipboard_text(contact)
        _send_combo(0x11, 0x46)  # Ctrl+F
        time.sleep(0.3)
        _send_combo(0x11, 0x41)  # Ctrl+A
        _send_combo(0x11, 0x56)  # Ctrl+V
        time.sleep(0.8)
        _send_vk(0x28)  # Down
        time.sleep(0.15)
        _send_vk(0x0D)  # Enter
        time.sleep(0.5)


def read_whatsapp_messages(contact: str = "", limit: int = 8) -> dict[str, Any]:
    """Read visible recent messages from WhatsApp Desktop via Windows UI Automation."""
    if sys.platform != "win32":
        return {"ok": False, "action": "read_whatsapp_messages", "oled_text": "Unsupported OS", "summary": "WhatsApp reading is only supported on Windows."}
    clean_contact = (contact or "").strip()
    max_items = max(1, min(20, int(limit or 8)))
    try:
        _focus_whatsapp_chat(clean_contact)
    except Exception as exc:
        return {"ok": False, "action": "read_whatsapp_messages", "oled_text": "WhatsApp failed", "summary": str(exc)}

    ps = (
        "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
        "$root = [System.Windows.Automation.AutomationElement]::RootElement; "
        "$win = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, "
        "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, 'WhatsApp'))); "
        "if ($null -eq $win) { exit 2 }; "
        "$items = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
        "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem))); "
        "$out = @(); "
        "foreach ($it in $items) { "
        "  $n = ($it.Current.Name -replace \"\\s+\", ' ').Trim(); "
        "  if ($n.Length -gt 1) { $out += $n } "
        "} "
        f"$out | Select-Object -Last {max_items} | ForEach-Object {{ Write-Output $_ }}"
    )
    res = _run_ps(ps, timeout=10.0)
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if not lines:
        return {
            "ok": False,
            "action": "read_whatsapp_messages",
            "oled_text": "No msgs found",
            "summary": "Could not read visible messages from WhatsApp (ensure the chat is open and unlocked).",
        }
    return {
        "ok": True,
        "action": "read_whatsapp_messages",
        "contact": clean_contact,
        "messages": lines,
        "oled_text": "Read WhatsApp",
        "summary": "Recent WhatsApp messages:\n" + "\n".join(f"- {m}" for m in lines),
    }


def call_whatsapp(contact: str, video: bool = False) -> dict[str, Any]:
    """Start a WhatsApp Desktop voice or video call with a contact."""
    if sys.platform != "win32":
        return {"ok": False, "action": "call_whatsapp", "oled_text": "Unsupported OS", "summary": "WhatsApp calling is only supported on Windows."}
    clean_contact = (contact or "").strip()
    if not clean_contact:
        return {"ok": False, "action": "call_whatsapp", "oled_text": "Missing contact", "summary": "Contact name or number is required."}
    try:
        _focus_whatsapp_chat(clean_contact)
    except Exception as exc:
        return {"ok": False, "action": "call_whatsapp", "oled_text": "WhatsApp failed", "summary": str(exc)}

    target_kw = "Video call" if video else "Voice call"
    alt_kw = "Video" if video else "Audio call"
    ps = (
        "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
        "$root = [System.Windows.Automation.AutomationElement]::RootElement; "
        "$win = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, "
        "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, 'WhatsApp'))); "
        "if ($null -eq $win) { exit 2 }; "
        "$btns = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
        "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))); "
        "foreach ($b in $btns) { "
        "  $n = $b.Current.Name; "
        f"  if ($n -like '*{target_kw}*' -or $n -like '*{alt_kw}*') {{ "
        "    try { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output $n; exit 0 } catch {} "
        "  } "
        "} exit 3"
    )
    res = _run_ps(ps, timeout=10.0)
    kind_label = "video call" if video else "voice call"
    if res.returncode == 0:
        return {
            "ok": True,
            "action": "call_whatsapp",
            "contact": clean_contact,
            "oled_text": f"Calling {clean_contact[:12]}",
            "summary": f"Started WhatsApp {kind_label} with {clean_contact}.",
        }
    return {
        "ok": False,
        "action": "call_whatsapp",
        "contact": clean_contact,
        "oled_text": "Call btn missing",
        "summary": f"Opened {clean_contact}'s chat on WhatsApp, but could not find the {kind_label} button.",
    }


def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
    """Send an email via configured SMTP, or open pre-filled Gmail/mailto composer."""
    clean_to = (to or "").strip()
    clean_subj = (subject or "").strip()
    clean_body = (body or "").strip()
    if not clean_to or not clean_subj:
        return {"ok": False, "action": "send_email", "oled_text": "Missing info", "summary": "Recipient email and subject are required."}

    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.getenv("SMTP_PORT", "587"))

    if smtp_user and smtp_pass:
        import smtplib
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["From"] = smtp_user
        msg["To"] = clean_to
        msg["Subject"] = clean_subj
        msg.set_content(clean_body)
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            return {
                "ok": True,
                "action": "send_email",
                "to": clean_to,
                "oled_text": "Email sent",
                "summary": f"Email sent to {clean_to} with subject '{clean_subj}'.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "action": "send_email",
                "to": clean_to,
                "oled_text": "Email failed",
                "summary": f"SMTP send failed: {exc}",
            }

    # Fallback: open pre-filled Gmail compose URL (or mailto:)
    gmail_url = (
        "https://mail.google.com/mail/?view=cm&fs=1"
        f"&to={urllib.parse.quote(clean_to)}"
        f"&su={urllib.parse.quote(clean_subj)}"
        f"&body={urllib.parse.quote(clean_body)}"
    )
    webbrowser.open(gmail_url, new=2)
    return {
        "ok": True,
        "action": "send_email",
        "to": clean_to,
        "oled_text": "Drafted email",
        "summary": (
            f"Opened pre-filled email draft to {clean_to} in Gmail (SMTP_USER/SMTP_PASSWORD not configured in .env for silent background sending)."
        ),
    }


def dispatch_app_tool(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    params = args or {}
    if name == "open_app":
        return open_app(str(params.get("app_name", "")))
    if name == "close_app":
        return close_app(str(params.get("app_name", "")))
    if name == "open_website":
        return open_website(
            str(params.get("target", "")),
            kind=str(params.get("kind", "url")),
        )
    if name == "media_control":
        return media_control(str(params.get("action", "play_pause")))
    if name == "create_folder":
        return create_folder(
            str(params.get("name", "")),
            location=str(params.get("location", "desktop")),
        )
    if name == "send_whatsapp_message":
        return send_whatsapp_message(
            str(params.get("contact", "")),
            str(params.get("message", "")),
        )
    if name == "get_system_info":
        return get_system_info()
    if name == "create_note":
        return create_note(
            str(params.get("title", "")),
            str(params.get("content", "")),
        )
    if name == "take_screenshot":
        return take_screenshot(str(params.get("filename", "")))
    if name == "system_control":
        return system_control(str(params.get("action", "")))
    if name == "device_control":
        raw_val = params.get("value")
        val = int(raw_val) if raw_val is not None else None
        return device_control(
            str(params.get("target", "")),
            str(params.get("action", "")),
            value=val,
        )
    if name == "clock_control":
        return clock_control(
            str(params.get("mode", "stopwatch")),
            action=str(params.get("action", "open")),
        )
    if name == "search_website":
        return search_website(
            str(params.get("site", "")),
            str(params.get("query", "")),
        )
    if name == "read_whatsapp_messages":
        return read_whatsapp_messages(
            contact=str(params.get("contact", "")),
            limit=int(params.get("limit", 8) or 8),
        )
    if name == "call_whatsapp":
        return call_whatsapp(
            str(params.get("contact", "")),
            video=bool(params.get("video", False)),
        )
    if name == "send_email":
        return send_email(
            str(params.get("to", "")),
            str(params.get("subject", "")),
            str(params.get("body", "")),
        )
    if name == "led_control":
        return {
            "ok": False,
            "action": "led_control",
            "oled_text": "No Arduino",
            "summary": "LED control requires an active Arduino serial connection.",
        }
    return {"ok": False, "action": name, "oled_text": "Unknown tool", "summary": f"Unknown tool '{name}'."}
