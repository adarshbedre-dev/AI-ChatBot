"""Standalone laptop-only launcher for PIPPO (no Arduino hardware required)."""

import argparse
import os
import sys

import bridge
import launch_app


def _run_terminal_loop() -> None:
    """Optional terminal chat/voice mode on laptop without Arduino or browser."""
    ctrl = bridge.VoiceAssistantController(isolate_guest_memory=True)
    ctrl.notify_ui_connected()
    print(
        "PIPPO Laptop Mode (CLI) ready. Type a message, or press Enter on an empty line to exit.",
        flush=True,
    )
    try:
        while True:
            try:
                user_text = input("\nYou: ").strip()
            except EOFError:
                break
            if not user_text:
                break
            turn = ctrl.ask_text(user_text, speak=True, source="desktop")
            if turn.get("ai_reply"):
                print(f"PIPPO: {turn['ai_reply']}", flush=True)
    except KeyboardInterrupt:
        print("\nExiting PIPPO Laptop Mode.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run PIPPO in standalone laptop-only mode (no Arduino hardware required)."
    )
    parser.add_argument(
        "--url",
        default=launch_app.DEFAULT_URL,
        help="Server URL (default: http://127.0.0.1:8000 or BOT_SERVER_URL).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the local server without opening the desktop app window.",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run directly in the terminal instead of opening the desktop app UI.",
    )
    args = parser.parse_args()

    # Disable Arduino serial bridge & OLED wake wait so PIPPO runs 100% on laptop hardware.
    os.environ["RUN_BRIDGE"] = "0"
    os.environ["PIPPO_WAIT_FOR_UI"] = "0"

    if args.cli:
        _run_terminal_loop()
        return

    print("Starting PIPPO in standalone Laptop Mode (no Arduino required)...", flush=True)
    launch_app.launch(args.url, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
