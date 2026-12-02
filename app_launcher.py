import ctypes
import os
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
        "aliases": ["spotify", "spotify app", "music"],
    },
    "chrome": {
        "label": "Google Chrome",
        "icon": "🌐",
        "category": "browser",
        "exe": "chrome.exe",
        "aumid": "Chrome",
        "aliases": ["chrome", "google chrome", "browser"],
    },
    "edge": {
        "label": "Microsoft Edge",
        "icon": "🧭",
        "category": "browser",
        "exe": "msedge.exe",
        "aumid": "MSEdge",
        "aliases": ["edge", "microsoft edge", "msedge"],
    },
    "vscode": {
        "label": "VS Code",
        "icon": "💻",
        "category": "dev",
        "exe": "code.exe",
        "aumid": "Microsoft.VisualStudioCode",
        "aliases": ["vscode", "vs code", "visual studio code", "code"],
    },
    "whatsapp": {
        "label": "WhatsApp",
        "icon": "💬",
        "category": "social",
        "uri": "whatsapp:",
        "aumid": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
        "aliases": ["whatsapp", "whats app"],
    },
    "calculator": {
        "label": "Calculator",
        "icon": "🧮",
        "category": "utility",
        "exe": "calc.exe",
        "aliases": ["calculator", "calc"],
    },
    "notepad": {
        "label": "Notepad",
        "icon": "📝",
        "category": "utility",
        "exe": "notepad.exe",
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
        "aliases": ["terminal", "powershell", "cmd", "command prompt", "shell"],
    },
    "settings": {
        "label": "Windows Settings",
        "icon": "⚙",
        "category": "system",
        "uri": "ms-settings:",
        "aliases": ["settings", "windows settings", "control panel"],
    },
    "paint": {
        "label": "Paint",
        "icon": "🎨",
        "category": "utility",
        "exe": "mspaint.exe",
        "aliases": ["paint", "mspaint"],
    },
    "camera": {
        "label": "Camera",
        "icon": "📷",
        "category": "utility",
        "uri": "microsoft.windows.camera:",
        "aliases": ["camera", "webcam"],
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
            "File Explorer, Terminal, Settings, Paint, or Camera)."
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


def dispatch_app_tool(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    params = args or {}
    if name == "open_app":
        return open_app(str(params.get("app_name", "")))
    if name == "open_website":
        return open_website(
            str(params.get("target", "")),
            kind=str(params.get("kind", "url")),
        )
    if name == "media_control":
        return media_control(str(params.get("action", "play_pause")))
    return {"ok": False, "action": name, "oled_text": "Unknown tool", "summary": f"Unknown tool '{name}'."}
