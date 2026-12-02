import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import app_launcher
import bridge
import server


class FakeSerial:
    def __init__(self):
        self.port = "COM11"
        self.is_open = True
        self.written: list[bytes] = []

    @property
    def in_waiting(self) -> int:
        return 0

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def flush(self) -> None:
        pass

    def reset_input_buffer(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


class AppLauncherUnitTests(unittest.TestCase):
    def test_resolve_and_open_known_apps(self):
        self.assertEqual(app_launcher.resolve_app_key("Google Chrome"), "chrome")
        self.assertEqual(app_launcher.resolve_app_key("vs code"), "vscode")
        self.assertEqual(app_launcher.resolve_app_key("Spotify app"), "spotify")

        with patch("app_launcher._launch_windows_target") as mock_launch:
            res = app_launcher.open_app("spotify")
        self.assertTrue(res["ok"])
        self.assertEqual(res["app_key"], "spotify")
        self.assertEqual(res["oled_text"], "Opened Spotify")
        mock_launch.assert_called_once()

        unknown = app_launcher.open_app("photoshop_nonexistent")
        self.assertFalse(unknown["ok"])

    def test_open_website_and_media_keys(self):
        with patch("app_launcher.webbrowser.open") as mock_web:
            r1 = app_launcher.open_website("youtube")
            r2 = app_launcher.open_website("lo-fi beats", kind="youtube")
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["url"], "https://www.youtube.com")
        self.assertIn("search_query=lo-fi+beats", r2["url"])
        self.assertEqual(mock_web.call_count, 2)

        with patch("app_launcher._send_vk") as mock_vk:
            m = app_launcher.media_control("next")
        self.assertTrue(m["ok"])
        mock_vk.assert_called_once_with(app_launcher._VK_MEDIA_NEXT_TRACK)


class AppLauncherIntegrationTests(unittest.TestCase):
    def test_gemini_executes_open_app_and_oled_shows_action(self):
        class FakeChat:
            def __init__(self):
                self.calls = 0

            def send_message(self, payload):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(name="open_app", args={"app_name": "spotify"})
                        ],
                        text="",
                    )
                return SimpleNamespace(
                    function_calls=[],
                    text="Opened Spotify for you, Master.",
                )

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "apps.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.genai.Client") as mock_client_cls:
                mock_client_cls.return_value.chats.create.return_value = FakeChat()
                ctrl = bridge.VoiceAssistantController(db_path=db_path, hydrate_memory=False)

            fake_ser = FakeSerial()
            ctrl.ser = fake_ser
            with patch("app_launcher._launch_windows_target"):
                turn = ctrl.ask_text("Open Spotify", speak=False)

        self.assertIn("Opened Spotify", turn["ai_reply"])
        raw_out = b"".join(fake_ser.written)
        self.assertIn(b"ACTION|Opened Spotify\n", raw_out)

    def test_apps_media_sessions_and_voice_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "routes.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ) as mock_groq_cls, patch("bridge.GeminiResponder") as mock_gem_cls:
                mock_groq_cls.return_value.audio.transcriptions.create.return_value = "Open Chrome"
                mock_gem = mock_gem_cls.return_value
                mock_gem.last_model_used = "gemini-3.5-flash-lite"
                mock_gem.loaded_turn_ids = set()
                mock_gem.last_actions = []
                mock_gem.ask.return_value = "Opening Chrome."
                ctrl = bridge.VoiceAssistantController(db_path=db_path, hydrate_memory=False)
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client:
                apps_resp = client.get("/api/apps")
                self.assertEqual(apps_resp.status_code, 200)
                keys = {a["key"] for a in apps_resp.json()["apps"]}
                self.assertTrue({"spotify", "chrome", "vscode", "whatsapp"}.issubset(keys))

                with patch("app_launcher._launch_windows_target"):
                    open_resp = client.post("/api/apps/open", json={"app_name": "vscode"})
                self.assertEqual(open_resp.status_code, 200)
                self.assertTrue(open_resp.json()["ok"])

                with patch("app_launcher.webbrowser.open"):
                    web_resp = client.post(
                        "/api/apps/url", json={"target": "github", "kind": "url"}
                    )
                self.assertEqual(web_resp.status_code, 200)
                self.assertTrue(web_resp.json()["ok"])

                with patch("app_launcher._send_vk"):
                    med_resp = client.post("/api/media/control", json={"action": "play_pause"})
                self.assertEqual(med_resp.status_code, 200)
                self.assertTrue(med_resp.json()["ok"])

                voice_resp = client.post(
                    "/api/voice?speak=false",
                    content=b"fake-audio-bytes",
                    headers={"X-Audio-Filename": "desktop.webm"},
                )
                self.assertEqual(voice_resp.status_code, 200)
                self.assertEqual(voice_resp.json()["turn"]["user_text"], "Open Chrome")

                sess_resp = client.get("/api/sessions")
                self.assertEqual(sess_resp.status_code, 200)
                self.assertEqual(len(sess_resp.json()["items"]), 1)


if __name__ == "__main__":
    unittest.main()
