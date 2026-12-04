import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import urlparse, urlunparse
from urllib.request import Request, urlopen
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_URL = os.getenv("BOT_SERVER_URL", "http://127.0.0.1:8000").strip() or "http://127.0.0.1:8000"


def get_app_profile_dir() -> Path:
    """Dedicated Edge/Chrome profile dir so PIPPO launches its own closeable process tree."""
    local_app_data = os.getenv("LOCALAPPDATA")
    root = Path(local_app_data) if local_app_data else Path.home()
    profile_dir = root / "PippoVoiceAssistant" / "browser_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def is_server_healthy(base_url: str, timeout: float = 1.0) -> bool:
    try:
        with urlopen(f"{base_url.rstrip('/')}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except (URLError, OSError, ValueError):
        return False


def request_server_shutdown(base_url: str, timeout: float = 1.0) -> bool:
    """Ask the running PIPPO server to notify open UIs and shut down cleanly."""
    try:
        req = Request(f"{base_url.rstrip('/')}/api/shutdown", data=b"", method="POST")
        with urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except (URLError, OSError, ValueError):
        return False


def _is_local_url(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "0.0.0.0"}


def _is_port_available(port: int, host: str = "0.0.0.0") -> bool:
    """Return True only if we can bind exclusively to `(host, port)` right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def pick_available_port(preferred_port: int = 8000, max_tries: int = 25) -> int:
    """Return `preferred_port` if bindable, otherwise the next free local TCP port."""
    bind_host = os.getenv("SERVER_HOST", "0.0.0.0").strip() or "0.0.0.0"
    for candidate in range(preferred_port, preferred_port + max_tries):
        if _is_port_available(candidate, bind_host):
            return candidate
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((bind_host, 0))
        return int(sock.getsockname()[1])


def _replace_url_port(base_url: str, port: int) -> str:
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    netloc = f"{host}:{port}"
    return urlunparse(parsed._replace(netloc=netloc)).rstrip("/")


def find_app_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def open_desktop_window(url: str) -> subprocess.Popen | None:
    browser = find_app_browser()
    if browser:
        profile_dir = get_app_profile_dir()
        return subprocess.Popen(
            [
                browser,
                f"--app={url}",
                "--window-size=1140,760",
                f"--user-data-dir={profile_dir}",
                "--disk-cache-size=1",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    webbrowser.open(url)
    return None


def close_desktop_window(app_proc: subprocess.Popen | None) -> None:
    """Close the dedicated desktop app browser window process tree if still open."""
    if app_proc is None:
        return
    if app_proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(app_proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=3.0,
            )
        else:
            app_proc.terminate()
            app_proc.wait(timeout=3.0)
    except Exception:
        try:
            app_proc.kill()
        except Exception:
            pass


def launch(url: str = DEFAULT_URL, *, open_browser: bool = True) -> None:
    target = url.rstrip("/")
    server_proc: subprocess.Popen | None = None
    app_proc: subprocess.Popen | None = None

    try:
        if not is_server_healthy(target):
            if not _is_local_url(target):
                print(f"Remote bot server at {target} is unreachable; opening UI anyway.")
            else:
                parsed = urlparse(target)
                preferred_port = parsed.port or (443 if parsed.scheme == "https" else 8000)
                chosen_port = pick_available_port(preferred_port)
                if chosen_port != preferred_port:
                    target = _replace_url_port(target, chosen_port)
                    print(
                        f"Port {preferred_port} is currently in use; starting PIPPO on port {chosen_port}...",
                        flush=True,
                    )
                print(f"Starting local PIPPO server at {target}...", flush=True)
                env = os.environ.copy()
                env["PIPPO_WAIT_FOR_UI"] = "1" if open_browser else "0"
                env["SERVER_PORT"] = str(chosen_port)
                server_proc = subprocess.Popen(
                    [sys.executable, str(BASE_DIR / "server.py")],
                    cwd=str(BASE_DIR),
                    env=env,
                )
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    if server_proc.poll() is not None:
                        raise RuntimeError("Local server exited unexpectedly during startup.")
                    if is_server_healthy(target):
                        break
                    time.sleep(0.25)
                else:
                    server_proc.terminate()
                    raise RuntimeError("Timed out waiting for local server health check.")

        if open_browser:
            print(f"Opening PIPPO Desktop App -> {target}", flush=True)
            app_proc = open_desktop_window(target)

        if server_proc is not None:
            print(
                "PIPPO Desktop App running. Close the window or press Ctrl+C to stop PIPPO.",
                flush=True,
            )
            app_started_at = time.monotonic()
            while server_proc.poll() is None:
                if app_proc is not None and app_proc.poll() is not None:
                    # Only auto-stop server if the launched browser owned its own window
                    if time.monotonic() - app_started_at >= 1.5:
                        print("PIPPO Desktop window closed; stopping local server...", flush=True)
                        break
                    app_proc = None
                time.sleep(0.35)
    except KeyboardInterrupt:
        print("\nStopping PIPPO server & closing desktop window...", flush=True)
    finally:
        if server_proc is not None and server_proc.poll() is None:
            request_server_shutdown(target)
            try:
                server_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                server_proc.terminate()
                try:
                    server_proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    server_proc.kill()
                    server_proc.wait()
        close_desktop_window(app_proc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch PIPPO AI Voice Assistant Desktop App")
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help="Bot server URL (default: http://127.0.0.1:8000 or BOT_SERVER_URL).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start local server (if needed) without opening a window.",
    )
    args = parser.parse_args()
    launch(args.url, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
