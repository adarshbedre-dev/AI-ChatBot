from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


class StealthAuthAndSidebarTests(unittest.TestCase):
    def test_voice_never_auto_unlocks_without_code_and_ui_is_clean(self):
        import bridge
        import server

        class FakeChat:
            def send_message(self, prompt):
                return SimpleNamespace(function_calls=[], text="Yeah, nice try.")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "stealth.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ) as mock_groq_cls, patch("bridge.genai.Client") as mock_client_cls:
                mock_client_cls.return_value.chats.create.return_value = FakeChat()
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path, hydrate_memory=False, master_code="1234"
                )
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client:
                # 1. Voice audio without secret code NEVER auto-unlocks Master mode
                mock_groq_cls.return_value.audio.transcriptions.create.return_value = "Hey Pippo open Chrome"
                resp = client.post(
                    "/api/voice?speak=false",
                    content=b"RIFF-fake-voice-bytes",
                    headers={"X-Audio-Filename": "guest.wav"},
                )
                self.assertEqual(resp.status_code, 200)
                self.assertFalse(ctrl.owner_verified)
                self.assertFalse(ctrl.extra_personas_unlocked)

                # 2. Voiceprint API routes are eliminated
                self.assertEqual(client.get("/api/voiceprint").status_code, 404)

                # 3. Upgraded UI removes Hardware, Server, Voice ID, and Export buttons
                html = client.get("/").text
                self.assertNotIn("tele-port", html)
                self.assertNotIn("host-form", html)
                self.assertNotIn("voice-panel", html)
                self.assertNotIn("export-json-btn", html)
                self.assertNotIn("export-csv-btn", html)
                self.assertIn('data-persona-choice="exam"', html)
                self.assertIn("extra-persona hidden", html)

                # 4. Static assets disable caching and app.js does not reference removed DOM IDs
                for asset_path in ("/", "/styles.css", "/app.js"):
                    res = client.get(asset_path)
                    self.assertEqual(res.status_code, 200)
                    self.assertIn("no-store", res.headers.get("cache-control", ""))

                js = client.get("/app.js").text
                for removed_ref in (
                    "toggleHostBtn",
                    "hostForm",
                    "currentHostLabel",
                    "hostInput",
                ):
                    self.assertNotIn(removed_ref, js)

                # 5. notify_ui_ready transitions desktop status to READY even without Arduino serial
                ctrl.notify_ui_ready()
                self.assertEqual(ctrl.status, "READY")


if __name__ == "__main__":
    unittest.main()
