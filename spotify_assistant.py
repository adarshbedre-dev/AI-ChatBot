import asyncio
import base64
import ctypes
import ctypes.wintypes as wintypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

SPOTIFY_APP_AUMID = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"

# Virtual-key codes for fallback hardware media controls on Windows
_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_STOP = 0xB2
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_KEYUP = 0x0002

SPOTIFY_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "open_spotify",
        "description": "Open the Spotify desktop application on the user's laptop.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "play_spotify_song",
        "description": (
            "Search for and start playing a requested song, artist, album, or playlist "
            "on the user's Spotify desktop app."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Song name and optional artist/singer, e.g. 'Blinding Lights by The Weeknd'.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "control_spotify",
        "description": (
            "Control active Spotify music playback: pause, resume/play, skip to next song, "
            "or go back to previous song."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["pause", "resume", "play_pause", "next", "previous"],
                    "description": "Playback action to perform on Spotify.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "get_now_playing",
        "description": "Get the currently playing or paused song name, singer/artist, and status from Spotify.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]


def _default_now_playing(paused_by_pippo: bool = False) -> dict[str, Any]:
    return {
        "status": "closed",
        "song": "",
        "singer": "",
        "album": "",
        "poster_url": "",
        "app_id": "",
        "paused_by_pippo": paused_by_pippo,
    }


def _send_media_vk(vk_code: int) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, 0)


def fetch_itunes_poster(song: str, singer: str = "") -> str:
    """Fallback public poster lookup via iTunes Search JSON (no API key needed)."""
    term = " ".join(part for part in (song.strip(), singer.strip()) if part).strip()
    if not term:
        return ""
    url = (
        "https://itunes.apple.com/search?"
        + urllib.parse.urlencode({"term": term, "entity": "song", "limit": 1})
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PIPPO-VoiceBot/1.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        results = payload.get("results") or []
        if not results:
            return ""
        art = str(results[0].get("artworkUrl100") or "").strip()
        if not art:
            return ""
        return art.replace("100x100bb", "600x600bb")
    except Exception:
        return ""


def _read_winrt_smtc_snapshot(include_poster: bool = True) -> dict[str, Any]:
    """Query Windows GlobalSystemMediaTransportControlsSessionManager for Spotify/media state."""
    if sys.platform != "win32":
        return _default_now_playing()

    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )
    from winrt.windows.storage.streams import Buffer, InputStreamOptions

    async def _query() -> dict[str, Any]:
        mgr = await SessionManager.request_async()
        sessions = list(mgr.get_sessions() or [])
        if not sessions:
            return _default_now_playing()

        target = None
        for s in sessions:
            app_id = str(getattr(s, "source_app_user_model_id", "") or "")
            if "spotify" in app_id.lower():
                target = s
                break
        if target is None:
            target = mgr.get_current_session() or sessions[0]

        app_id = str(getattr(target, "source_app_user_model_id", "") or "")
        info = target.get_playback_info()
        raw_status = info.playback_status if info else None
        if raw_status == PlaybackStatus.PLAYING:
            status = "playing"
        elif raw_status in (PlaybackStatus.PAUSED, PlaybackStatus.STOPPED, PlaybackStatus.CHANGING):
            status = "paused"
        else:
            status = "closed"

        props = await target.try_get_media_properties_async()
        song = str(getattr(props, "title", "") or "").strip() if props else ""
        singer = str(getattr(props, "artist", "") or "").strip() if props else ""
        album = str(getattr(props, "album_title", "") or "").strip() if props else ""

        poster_url = ""
        if include_poster and props is not None and getattr(props, "thumbnail", None) is not None:
            try:
                stream = await props.thumbnail.open_read_async()
                size = int(stream.size)
                if 0 < size <= 2_500_000:
                    buf = Buffer(size)
                    await stream.read_async(buf, size, InputStreamOptions.NONE)
                    raw_bytes = bytes(buf)
                    if raw_bytes:
                        mime = str(getattr(stream, "content_type", "") or "image/jpeg").strip()
                        if not mime.startswith("image/"):
                            mime = "image/jpeg"
                        b64 = base64.b64encode(raw_bytes).decode("ascii")
                        poster_url = f"data:{mime};base64,{b64}"
            except Exception:
                poster_url = ""

        return {
            "status": status,
            "song": song,
            "singer": singer,
            "album": album,
            "poster_url": poster_url,
            "app_id": app_id,
            "paused_by_pippo": False,
        }

    return asyncio.run(_query())


def _run_winrt_smtc_command(action: str) -> tuple[bool, str]:
    """Execute play/pause/next/previous directly on the Spotify SMTC session."""
    if sys.platform != "win32":
        return False, "not_windows"

    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )

    async def _run() -> tuple[bool, str]:
        mgr = await SessionManager.request_async()
        sessions = list(mgr.get_sessions() or [])
        if not sessions:
            return False, "no_session"

        target = None
        for s in sessions:
            app_id = str(getattr(s, "source_app_user_model_id", "") or "")
            if "spotify" in app_id.lower():
                target = s
                break
        if target is None:
            target = mgr.get_current_session() or sessions[0]

        info = target.get_playback_info()
        raw_status = info.playback_status if info else None

        if action == "pause_if_playing":
            if raw_status != PlaybackStatus.PLAYING:
                return False, "not_playing"
            ok = bool(await target.try_pause_async())
            return ok, "paused" if ok else "pause_failed"

        if action == "resume":
            if raw_status == PlaybackStatus.PLAYING:
                return True, "already_playing"
            ok = bool(await target.try_play_async())
            return ok, "resumed" if ok else "resume_failed"

        if action == "pause":
            ok = bool(await target.try_pause_async())
            return ok, "paused" if ok else "pause_failed"

        if action == "play":
            ok = bool(await target.try_play_async())
            return ok, "playing" if ok else "play_failed"

        if action == "play_pause":
            ok = bool(await target.try_toggle_play_pause_async())
            return ok, "toggled" if ok else "toggle_failed"

        if action == "next":
            ok = bool(await target.try_skip_next_async())
            return ok, "next" if ok else "next_failed"

        if action == "previous":
            ok = bool(await target.try_skip_previous_async())
            return ok, "previous" if ok else "previous_failed"

        return False, f"unknown_action:{action}"

    return asyncio.run(_run())


def _find_spotify_hwnd() -> int:
    """Locate the main visible Spotify desktop window (even if title changes during navigation)."""
    if sys.platform != "win32":
        return 0
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    hwnd = 0
    best_hwnd = 0
    best_area = 0
    fallback_hwnd = 0
    while True:
        hwnd = user32.FindWindowExW(0, hwnd, None, None)
        if not hwnd:
            break
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            continue
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            continue
        try:
            buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                continue
            if "spotify.exe" not in buf.value.lower():
                continue
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            if "Chrome_WidgetWin" not in cls.value:
                continue
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
            if user32.IsWindowVisible(hwnd) and area > best_area and (rect.right - rect.left) >= 300:
                best_area = area
                best_hwnd = int(hwnd)
            elif not fallback_hwnd:
                fallback_hwnd = int(hwnd)
        finally:
            kernel32.CloseHandle(handle)
    return best_hwnd or fallback_hwnd


def _focus_hwnd(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    else:
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
    fg = user32.GetForegroundWindow()
    cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_tid, cur_tid, False)


def _send_unicode_text(text: str) -> None:
    """Type text cleanly into the focused window using Win32 KEYEVENTF_UNICODE."""
    if sys.platform != "win32" or not text:
        return

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_ubyte * 28)]

        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    inputs = []
    for ch in text:
        code = ord(ch)
        inputs.append(INPUT(type=1, u=INPUT._U(ki=KEYBDINPUT(0, code, 0x0004, 0, None))))
        inputs.append(INPUT(type=1, u=INPUT._U(ki=KEYBDINPUT(0, code, 0x0004 | 0x0002, 0, None))))
    arr = (INPUT * len(inputs))(*inputs)
    ctypes.windll.user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))


def _send_combo(*vk_codes: int) -> None:
    if sys.platform != "win32" or not vk_codes:
        return
    user32 = ctypes.windll.user32
    for vk in vk_codes:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    for vk in reversed(vk_codes):
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


def _quick_search_play(hwnd: int, query: str) -> bool:
    """Inside focused Spotify window: Ctrl+K -> type query -> Shift+Enter plays top result."""
    if sys.platform != "win32" or not hwnd or not query:
        return False
    _focus_hwnd(hwnd)
    time.sleep(0.12)
    _send_combo(0x11, 0x4B)  # Ctrl+K opens Quick Search bar
    time.sleep(0.22)
    _send_unicode_text(query)
    time.sleep(0.75)
    _send_combo(0x10, 0x0D)  # Shift+Enter plays top match
    return True


def _launch_spotify_uri(uri: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Spotify desktop launch is only implemented for Windows.")
    try:
        os.startfile(uri)
    except OSError:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{SPOTIFY_APP_AUMID}"])
        time.sleep(1.5)
        os.startfile(uri)


class SpotifyDesktopController:
    """Thread-safe controller for Spotify Desktop playback, SMTC now-playing, and auto-pause."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._paused_by_pippo = False
        self._poster_cache: dict[tuple[str, str], str] = {}

    @property
    def paused_by_pippo(self) -> bool:
        return self._paused_by_pippo

    def clear_pippo_pause_flag(self) -> None:
        with self._lock:
            self._paused_by_pippo = False

    def get_now_playing(self, *, include_poster: bool = True) -> dict[str, Any]:
        with self._lock:
            paused_flag = self._paused_by_pippo
        try:
            snap = _read_winrt_smtc_snapshot(include_poster=False)
        except Exception:
            snap = _default_now_playing(paused_by_pippo=paused_flag)

        snap["paused_by_pippo"] = paused_flag
        song = snap.get("song", "")
        singer = snap.get("singer", "")

        if include_poster and (song or singer):
            cache_key = (song, singer)
            cached = self._poster_cache.get(cache_key)
            if cached is not None:
                snap["poster_url"] = cached
            else:
                poster = ""
                try:
                    full_snap = _read_winrt_smtc_snapshot(include_poster=True)
                    poster = full_snap.get("poster_url", "")
                except Exception:
                    poster = ""
                if not poster and song:
                    poster = fetch_itunes_poster(song, singer)
                if len(self._poster_cache) > 64:
                    self._poster_cache.clear()
                self._poster_cache[cache_key] = poster
                snap["poster_url"] = poster

        return snap

    def pause_if_playing(self) -> bool:
        """Pause Spotify ONLY when currently playing; remembers ownership so PIPPO can resume cleanly."""
        try:
            ok, reason = _run_winrt_smtc_command("pause_if_playing")
        except Exception:
            ok, reason = False, "error"
        with self._lock:
            self._paused_by_pippo = bool(ok and reason == "paused")
            return self._paused_by_pippo

    def resume_if_paused(self) -> bool:
        """Resume Spotify ONLY if PIPPO paused it for the current interaction."""
        with self._lock:
            should_resume = self._paused_by_pippo
            self._paused_by_pippo = False
        if not should_resume:
            return False
        try:
            ok, _ = _run_winrt_smtc_command("resume")
            if ok:
                return True
        except Exception:
            pass
        _send_media_vk(_VK_MEDIA_PLAY_PAUSE)
        return True

    def open_spotify(self) -> dict[str, Any]:
        _launch_spotify_uri("spotify:")
        deadline = time.monotonic() + 3.5
        hwnd = 0
        while time.monotonic() < deadline:
            hwnd = _find_spotify_hwnd()
            if hwnd:
                _focus_hwnd(hwnd)
                break
            time.sleep(0.25)
        snap = self.get_now_playing(include_poster=True)
        return {
            "ok": True,
            "action": "open",
            "summary": "Opened Spotify desktop app.",
            "now_playing": snap,
        }

    def control_playback(self, action: str) -> dict[str, Any]:
        clean = action.strip().lower()
        alias_map = {
            "skip": "next",
            "change": "next",
            "next_track": "next",
            "prev": "previous",
            "back": "previous",
            "restart": "previous",
            "replay": "previous",
            "previous_track": "previous",
        }
        clean = alias_map.get(clean, clean)
        if clean == "open":
            return self.open_spotify()

        if clean in ("pause", "resume", "play", "next", "previous"):
            self.clear_pippo_pause_flag()

        before = self.get_now_playing(include_poster=False)
        before_song = before.get("song", "")

        ok = False
        try:
            if clean in ("next", "previous") and before.get("status") == "paused":
                _run_winrt_smtc_command("resume")
                time.sleep(0.15)
            smtc_action = "play" if clean == "resume" else clean
            ok, _ = _run_winrt_smtc_command(smtc_action)
        except Exception:
            ok = False

        vk_map = {
            "pause": _VK_MEDIA_PLAY_PAUSE,
            "resume": _VK_MEDIA_PLAY_PAUSE,
            "play": _VK_MEDIA_PLAY_PAUSE,
            "play_pause": _VK_MEDIA_PLAY_PAUSE,
            "next": _VK_MEDIA_NEXT_TRACK,
            "previous": _VK_MEDIA_PREV_TRACK,
            "stop": _VK_MEDIA_STOP,
        }

        if clean in ("next", "previous"):
            time.sleep(0.35)
            mid = self.get_now_playing(include_poster=False)
            if not ok or mid.get("song", "") == before_song:
                vk = vk_map.get(clean)
                if vk is not None:
                    _send_media_vk(vk)
                    ok = True
                    time.sleep(0.35)
            # Ensure skipped/changed track keeps playing cleanly
            after_skip = self.get_now_playing(include_poster=False)
            if after_skip.get("status") == "paused":
                try:
                    _run_winrt_smtc_command("play")
                except Exception:
                    _send_media_vk(_VK_MEDIA_PLAY_PAUSE)
        elif not ok:
            vk = vk_map.get(clean)
            if vk is not None:
                _send_media_vk(vk)
                ok = True
                time.sleep(0.25)
        else:
            time.sleep(0.25)

        snap = self.get_now_playing(include_poster=True)
        song = snap.get("song", "")
        singer = snap.get("singer", "")
        if clean in ("next", "previous") and song:
            summary = f"Switched to {song}" + (f" by {singer}" if singer else "") + "."
        else:
            summary = f"Spotify playback command '{clean}' executed."
        return {
            "ok": ok,
            "action": clean,
            "summary": summary,
            "now_playing": snap,
        }

    def play_song(self, query: str) -> dict[str, Any]:
        clean_query = " ".join(query.strip().split())
        if not clean_query:
            return {
                "ok": False,
                "action": "play_song",
                "summary": "No song query provided.",
                "now_playing": self.get_now_playing(include_poster=True),
            }

        self.clear_pippo_pause_flag()
        before_song = self.get_now_playing(include_poster=False).get("song", "")
        search_uri = "spotify:search:" + urllib.parse.quote(clean_query)
        _launch_spotify_uri(search_uri)

        hwnd = 0
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            hwnd = _find_spotify_hwnd()
            if hwnd:
                _focus_hwnd(hwnd)
                break
            time.sleep(0.2)

        played = False
        if hwnd:
            time.sleep(0.35)
            played = _quick_search_play(hwnd, clean_query)

        snap = self.get_now_playing(include_poster=False)
        if played:
            wait_until = time.monotonic() + 1.5
            while time.monotonic() < wait_until:
                snap = self.get_now_playing(include_poster=False)
                if snap.get("status") == "playing" and (
                    not before_song or snap.get("song") != before_song
                ):
                    break
                time.sleep(0.2)
            if snap.get("status") == "paused":
                try:
                    _run_winrt_smtc_command("play")
                except Exception:
                    _send_media_vk(_VK_MEDIA_PLAY_PAUSE)
                time.sleep(0.25)

        snap = self.get_now_playing(include_poster=True)

        song = snap.get("song") or clean_query
        singer = snap.get("singer") or ""
        if played and snap.get("status") == "playing":
            summary = f"Playing {song}" + (f" by {singer}" if singer else "") + " on Spotify."
        elif played:
            summary = f"Triggered playback for {clean_query} on Spotify."
        else:
            summary = (
                f"Opened Spotify search for '{clean_query}'. "
                "Could not auto-click Play from background UI."
            )

        return {
            "ok": played or True,
            "started": played,
            "action": "play_song",
            "query": clean_query,
            "summary": summary,
            "now_playing": snap,
        }


def dispatch_spotify_tool(
    controller: SpotifyDesktopController,
    name: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    params = args or {}
    if name == "open_spotify":
        return controller.open_spotify()
    if name == "play_spotify_song":
        return controller.play_song(str(params.get("query", "")))
    if name == "control_spotify":
        return controller.control_playback(str(params.get("action", "play_pause")))
    if name == "get_now_playing":
        snap = controller.get_now_playing(include_poster=True)
        song = snap.get("song", "")
        singer = snap.get("singer", "")
        status = snap.get("status", "closed")
        summary = (
            f"Spotify is {status}: {song}" + (f" by {singer}" if singer else "")
            if song
            else f"Spotify is currently {status}."
        )
        return {"ok": True, "action": "now_playing", "summary": summary, "now_playing": snap}
    return {"ok": False, "action": name, "summary": f"Unknown tool '{name}'."}
