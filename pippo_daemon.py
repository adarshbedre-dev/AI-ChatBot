import argparse
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time

import serial

import bridge
import launch_app

BASE_DIR = Path(__file__).resolve().parent
STARTUP_VBS_NAME = "PippoWakeDaemon.vbs"


def _windows_startup_dir() -> Path:
    appdata = os.getenv("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def install_startup_script() -> Path:
    startup_dir = _windows_startup_dir()
    startup_dir.mkdir(parents=True, exist_ok=True)
    vbs_path = startup_dir / STARTUP_VBS_NAME
    py_exe = Path(sys.executable)
    pythonw = py_exe.with_name("pythonw.exe")
    runner = str(pythonw if pythonw.is_file() else py_exe)
    script = str(BASE_DIR / "pippo_daemon.py")
    vbs_content = (
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.CurrentDirectory = "{BASE_DIR}"\n'
        f'WshShell.Run """{runner}"" ""{script}""", 0, False\n'
    )
    vbs_path.write_text(vbs_content, encoding="utf-8")
    return vbs_path


def remove_startup_script() -> bool:
    vbs_path = _windows_startup_dir() / STARTUP_VBS_NAME
    if vbs_path.is_file():
        vbs_path.unlink()
        return True
    return False


def wait_for_wake(ser: serial.Serial) -> bool:
    """Block reading serial until WAKE or BTN_DOWN arrives; return False on disconnect."""
    while True:
        if ser.in_waiting:
            line = ser.readline().decode("utf-8", errors="ignore").strip()
            if line in {"WAKE", "BTN_DOWN"}:
                return True
        time.sleep(0.05)


def run_daemon(
    url: str = launch_app.DEFAULT_URL,
    *,
    open_browser: bool = True,
    max_cycles: int | None = None,
) -> None:
    cycles = 0
    active_proc: subprocess.Popen | None = None
    print("PIPPO wake daemon listening. Tap D2 once to wake & launch...", flush=True)

    try:
        while max_cycles is None or cycles < max_cycles:
            if launch_app.is_server_healthy(url):
                time.sleep(1.5)
                continue

            ser: serial.Serial | None = None
            try:
                ser = bridge.connect_serial()
                bridge.send_oled(ser, "SLEEP", "")
                print(
                    f"[DAEMON] PIPPO is sleeping on {ser.port}. Tap D2 to wake...",
                    flush=True,
                )
                woke = wait_for_wake(ser)
            except (RuntimeError, serial.SerialException, OSError) as exc:
                print(f"[DAEMON] Waiting for Arduino ({exc})...", flush=True)
                time.sleep(3)
                continue
            finally:
                if ser is not None and ser.is_open:
                    ser.close()

            if not woke:
                continue

            cycles += 1
            print("[DAEMON] Wake signal received! Letting PIPPO peek, then launching...", flush=True)
            time.sleep(0.7)
            cmd = [sys.executable, str(BASE_DIR / "launch_app.py"), "--url", url]
            if not open_browser:
                cmd.append("--no-browser")
            active_proc = subprocess.Popen(cmd, cwd=str(BASE_DIR))
            active_proc.wait()
            active_proc = None
            print("[DAEMON] PIPPO returned to sleep.", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[DAEMON] Stopped.", flush=True)
    finally:
        if active_proc is not None and active_proc.poll() is None:
            launch_app.request_server_shutdown(url)
            try:
                active_proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                active_proc.terminate()
                try:
                    active_proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    active_proc.kill()


def acquire_single_instance_lock(name: str = "PippoWakeDaemonSingleInstance") -> int | None:
    """Acquire a Windows named mutex so double-clicking .vbs never spawns duplicate daemons."""
    if sys.platform != "win32":
        return 1
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, f"Local\\{name}")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def main() -> None:
    parser = argparse.ArgumentParser(description="PIPPO 1-Tap Wake Listener Daemon")
    parser.add_argument("--url", default=launch_app.DEFAULT_URL, help="Target server URL.")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Launch server without opening browser window.",
    )
    parser.add_argument(
        "--install-startup",
        action="store_true",
        help="Add silent auto-start entry to Windows Startup folder.",
    )
    parser.add_argument(
        "--remove-startup",
        action="store_true",
        help="Remove Windows Startup entry.",
    )
    args = parser.parse_args()

    if args.install_startup:
        path = install_startup_script()
        print(f"Installed Windows Startup launcher: {path}")
        return
    if args.remove_startup:
        removed = remove_startup_script()
        print("Removed Startup launcher." if removed else "No Startup launcher found.")
        return

    _instance_lock = acquire_single_instance_lock()
    if _instance_lock is None:
        print("[DAEMON] Another PIPPO wake daemon is already running.", flush=True)
        return

    run_daemon(args.url, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
