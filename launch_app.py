import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_URL = os.getenv("BOT_SERVER_URL", "http://127.0.0.1:8000").strip() or "http://127.0.0.1:8000"


def is_server_healthy(base_url: str, timeout: float = 1.0) -> bool:
    try:
        with urlopen(f"{base_url.rstrip('/')}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except (URLError, OSError, ValueError):
        return False


def _is_local_url(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "0.0.0.0"}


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


def open_desktop_window(url: str) -> None:
    browser = find_app_browser()
    if browser:
        subprocess.Popen(
            [browser, f"--app={url}", "--window-size=1140,760"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    webbrowser.open(url)


def launch(url: str = DEFAULT_URL, *, open_browser: bool = True) -> None:
    target = url.rstrip("/")
    server_proc: subprocess.Popen | None = None

    if not is_server_healthy(target):
        if not _is_local_url(target):
            print(f"Remote bot server at {target} is unreachable; opening UI anyway.")
        else:
            print(f"Starting local Emo server at {target}...", flush=True)
            env = os.environ.copy()
            env["PIPPO_WAIT_FOR_UI"] = "1" if open_browser else "0"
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
        print(f"Opening Emo Assistant window -> {target}", flush=True)
        open_desktop_window(target)

    if server_proc is not None:
        print("Emo Assistant running. Press Ctrl+C in this terminal to stop the server.", flush=True)
        try:
            server_proc.wait()
        except KeyboardInterrupt:
            print("\nStopping local server...", flush=True)
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()
                server_proc.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch Emo Voice Assistant Desktop App")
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
