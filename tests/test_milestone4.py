import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import bridge
import pippo_daemon
import server


class FakeSerial:
    def __init__(self, lines: list[bytes] | None = None):
        self.port = "COM11"
        self.is_open = True
        self.written: list[bytes] = []
        self._lines = list(lines or [])

    @property
    def in_waiting(self) -> int:
        return len(self._lines)

    def readline(self) -> bytes:
        return self._lines.pop(0) if self._lines else b""

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def flush(self) -> None:
        pass

    def reset_input_buffer(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


class IdleSleepAndDaemonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "sleep.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_controller_auto_sleeps_on_idle_timeout(self):
        events: list[dict] = []
        idle_called = threading.Event()
        fake_ser = FakeSerial()

        with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls, patch(
            "bridge.connect_serial", return_value=fake_ser
        ):
            mock_gem_cls.return_value.last_model_used = "gemini-3.5-flash-lite"
            ctrl = bridge.VoiceAssistantController(
                db_path=self.db_path,
                on_event=events.append,
                hydrate_memory=False,
                idle_timeout_seconds=1,
                on_idle_timeout=idle_called.set,
            )
            ctrl.run()

        self.assertTrue(idle_called.is_set())
        self.assertFalse(fake_ser.is_open)
        raw_out = b"".join(fake_ser.written)
        self.assertIn(b"SLEEP|\n", raw_out)
        self.assertTrue(any(e.get("type") == "sleep" for e in events))

    def test_daemon_wakes_closes_serial_and_launches_app(self):
        fake_ser = FakeSerial([b"WAKE\n"])
        proc_mock = MagicMock()
        proc_mock.wait.return_value = 0

        def assert_serial_closed_before_spawn(*_args, **_kwargs):
            self.assertFalse(fake_ser.is_open)
            return proc_mock

        with patch("pippo_daemon.launch_app.is_server_healthy", return_value=False), patch(
            "pippo_daemon.bridge.connect_serial", return_value=fake_ser
        ), patch(
            "pippo_daemon.subprocess.Popen", side_effect=assert_serial_closed_before_spawn
        ) as mock_popen:
            pippo_daemon.run_daemon("http://127.0.0.1:8000", open_browser=False, max_cycles=1)

        self.assertIn(b"SLEEP|\n", b"".join(fake_ser.written))
        mock_popen.assert_called_once()
        cmd = mock_popen.call_args[0][0]
        self.assertIn("--no-browser", cmd)
        proc_mock.wait.assert_called_once()

    def test_controller_waits_for_ui_wake_then_readies_on_ws_connect(self):
        fake_ser = FakeSerial()
        stop_event = threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "wake.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.GeminiResponder"):
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=False,
                    wait_for_ui_wake=True,
                    ui_wake_timeout_seconds=10.0,
                )
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            def _run():
                with patch("bridge.connect_serial", return_value=fake_ser):
                    ctrl.run(stop_event=stop_event)

            t = threading.Thread(target=_run, daemon=True)
            t.start()
            try:
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and b"BOOTING|\n" not in fake_ser.written:
                    time.sleep(0.02)
                self.assertIn(b"BOOTING|\n", fake_ser.written)
                self.assertEqual(ctrl.status, "BOOTING")
                self.assertNotIn(b"READY|Hold button to speak\n", fake_ser.written)

                with TestClient(app) as client:
                    with client.websocket_connect("/ws/live"):
                        deadline = time.monotonic() + 2.0
                        while (
                            time.monotonic() < deadline
                            and b"READY|Hold button to speak\n" not in fake_ser.written
                        ):
                            time.sleep(0.02)

                self.assertIn(b"READY|Hold button to speak\n", fake_ser.written)
                self.assertEqual(ctrl.status, "READY")
            finally:
                stop_event.set()
                t.join(timeout=2.0)

    def test_controller_ui_wake_timeout_auto_readies(self):
        fake_ser = FakeSerial()
        stop_event = threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "timeout_wake.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.GeminiResponder"):
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=False,
                    wait_for_ui_wake=True,
                    ui_wake_timeout_seconds=0.1,
                )

            def _run():
                with patch("bridge.connect_serial", return_value=fake_ser):
                    ctrl.run(stop_event=stop_event)

            t = threading.Thread(target=_run, daemon=True)
            t.start()
            try:
                deadline = time.monotonic() + 2.0
                while (
                    time.monotonic() < deadline
                    and b"READY|Hold button to speak\n" not in fake_ser.written
                ):
                    time.sleep(0.02)
                self.assertIn(b"BOOTING|\n", fake_ser.written)
                self.assertIn(b"READY|Hold button to speak\n", fake_ser.written)
                self.assertEqual(ctrl.status, "READY")
            finally:
                stop_event.set()
                t.join(timeout=2.0)

    def test_daemon_main_skips_when_already_running(self):
        with patch("pippo_daemon.acquire_single_instance_lock", return_value=None), patch(
            "pippo_daemon.run_daemon"
        ) as mock_run, patch("sys.argv", ["pippo_daemon.py"]):
            pippo_daemon.main()
        mock_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
