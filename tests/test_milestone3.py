import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import bridge
import db
import launch_app
import server


class StaticDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "ui.db"
        with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls:
            mock_gem = mock_gem_cls.return_value
            mock_gem.last_model_used = "gemini-3.5-flash-lite"
            mock_gem.loaded_turn_ids = set()
            mock_gem.ask.return_value = "UI test reply"
            self.mock_gem = mock_gem
            self.ctrl = bridge.VoiceAssistantController(
                db_path=self.db_path, hydrate_memory=False
            )
        self.app = server.create_app(
            db_path=self.db_path, controller=self.ctrl, start_bridge=False
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_static_ui_and_api_routes_coexist(self):
        with TestClient(self.app) as client:
            root = client.get("/")
            self.assertEqual(root.status_code, 200)
            self.assertIn("PIPPO", root.text)
            self.assertIn("/styles.css", root.text)
            self.assertIn("/app.js", root.text)

            css = client.get("/styles.css")
            self.assertEqual(css.status_code, 200)
            self.assertIn(".emo-oled", css.text)

            js = client.get("/app.js")
            self.assertEqual(js.status_code, 200)
            self.assertIn("/ws/live", js.text)

            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json()["ok"])

            with client.websocket_connect("/ws/live") as ws:
                _ = ws.receive_json()  # initial status
                ask = client.post("/api/ask", json={"prompt": "Ping UI", "speak": False})
                self.assertEqual(ask.status_code, 200)
                self.assertEqual(ask.json()["turn"]["ai_reply"], "UI test reply")

                seen = []
                for _ in range(6):
                    msg = ws.receive_json()
                    seen.append(msg)
                    if msg["type"] == "status" and msg.get("status") == "READY":
                        break
                sub_msgs = [m for m in seen if m["type"] == "subtitle"]
                self.assertEqual(len(sub_msgs), 1)
                self.assertEqual(sub_msgs[0]["text"], "UI test reply")

    def test_identity_settings_endpoints_and_persistence(self):
        prompt = bridge.build_system_instruction()
        self.assertIn("PIPPO", prompt)
        self.assertIn("Paragon of Inescapable Pain, Pyres & Omega", prompt)
        self.assertIn("Master", prompt)
        self.assertIn("Master Adarsh", prompt)

        with TestClient(self.app) as client:
            res = client.get("/api/settings")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["bot_name"], "PIPPO")
            self.assertEqual(res.json()["creator_name"], "Master Adarsh")

            with client.websocket_connect("/ws/live") as ws:
                _ = ws.receive_json()  # initial status
                patch_resp = client.patch(
                    "/api/settings",
                    json={"bot_name": "LORD PIPPO", "user_title": "Master"},
                )
                self.assertEqual(patch_resp.status_code, 200)
                self.assertEqual(patch_resp.json()["settings"]["bot_name"], "LORD PIPPO")
                evt = ws.receive_json()
                self.assertEqual(evt["type"], "settings")
                self.assertEqual(evt["settings"]["bot_name"], "LORD PIPPO")

            status_resp = client.get("/api/status")
            self.assertEqual(status_resp.json()["bot_name"], "LORD PIPPO")

        self.assertEqual(db.get_setting("bot_name", db_path=self.db_path), "LORD PIPPO")

        # Simulated restart loads persisted identity from SQLite
        with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls2:
            ctrl2 = bridge.VoiceAssistantController(
                db_path=self.db_path, hydrate_memory=False
            )
            self.assertEqual(ctrl2.get_settings()["bot_name"], "LORD PIPPO")
            mock_gem_cls2.return_value.update_identity.assert_called()


class LauncherTests(unittest.TestCase):
    def test_local_url_detection(self):
        self.assertTrue(launch_app._is_local_url("http://127.0.0.1:8000"))
        self.assertTrue(launch_app._is_local_url("http://localhost:8000"))
        self.assertFalse(launch_app._is_local_url("http://raspberrypi.local:8000"))
        self.assertFalse(launch_app._is_local_url("http://192.168.1.55:8000"))

    def test_open_desktop_window_uses_app_mode_when_browser_found(self):
        with patch("launch_app.find_app_browser", return_value=r"C:\Edge\msedge.exe"), patch(
            "launch_app.subprocess.Popen"
        ) as mock_popen:
            launch_app.open_desktop_window("http://127.0.0.1:8000")
            mock_popen.assert_called_once()
            args = mock_popen.call_args[0][0]
            self.assertEqual(args[0], r"C:\Edge\msedge.exe")
            self.assertIn("--app=http://127.0.0.1:8000", args)

    def test_pick_available_port_skips_busy_port(self):
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            occupied.bind(("0.0.0.0", 0))
            busy_port = occupied.getsockname()[1]
            chosen = launch_app.pick_available_port(preferred_port=busy_port, max_tries=10)
            self.assertNotEqual(chosen, busy_port)
            self.assertGreater(chosen, busy_port)
            replaced = launch_app._replace_url_port(f"http://127.0.0.1:{busy_port}", chosen)
            self.assertEqual(replaced, f"http://127.0.0.1:{chosen}")


if __name__ == "__main__":
    unittest.main()
