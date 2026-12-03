from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


class PersonaTests(unittest.TestCase):
    def test_persona_registry_and_voice_switch_commands(self):
        import personas

        items = personas.list_personas_public()
        ids = [item["id"] for item in items]
        self.assertEqual(ids, ["pippo", "girlfriend", "tsundere", "bro", "mature", "coach"])

        self.assertTrue(personas.get_persona("pippo").supports_tools)
        self.assertTrue(personas.get_persona("pippo").supports_master_mode)
        for pid in ("girlfriend", "tsundere", "bro", "mature", "coach"):
            spec = personas.get_persona(pid)
            self.assertFalse(spec.supports_tools)
            self.assertFalse(spec.supports_master_mode)

        self.assertEqual(personas.match_persona_switch_command("Switch to girlfriend mode"), "girlfriend")
        self.assertEqual(personas.match_persona_switch_command("Activate tsundere"), "tsundere")
        self.assertEqual(personas.match_persona_switch_command("Be my best friend"), "bro")
        self.assertEqual(personas.match_persona_switch_command("Switch to mature adult mode"), "mature")
        self.assertEqual(personas.match_persona_switch_command("Switch to relationship coach"), "coach")
        self.assertEqual(personas.match_persona_switch_command("Go back to main Pippo"), "pippo")

        # Negations and ordinary sentences should not hijack persona
        self.assertIsNone(personas.match_persona_switch_command("Don't switch to girlfriend mode"))
        self.assertIsNone(personas.match_persona_switch_command("What did my best friend say yesterday?"))
        self.assertIsNone(personas.match_persona_switch_command("How do I talk to a mature girl?"))

    def test_persona_switching_oled_dynamic_tts_and_no_master_on_convo_models(self):
        import bridge
        import personas
        import server

        class FakeSerial:
            def __init__(self):
                self.is_open = True
                self.port = "COM11"
                self.written = []

            def write(self, data):
                self.written.append(data)

            def flush(self):
                pass

            def reset_input_buffer(self):
                pass

        class FakeChat:
            def __init__(self):
                self.calls = 0

            def send_message(self, prompt):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(function_calls=[], text="Hey babe, missed you so much.")
                if self.calls == 2:
                    return SimpleNamespace(
                        function_calls=[SimpleNamespace(name="open_app", args={"app_name": "spotify"})],
                        text="Ask Pippo for Spotify, babe.",
                    )
                if self.calls == 3:
                    return SimpleNamespace(function_calls=[], text="Pippo is back. What do you want?")
                return SimpleNamespace(function_calls=[], text="Dude, let's crush this.")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "personas.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.genai.Client") as mock_client_cls:
                mock_client_cls.return_value.chats.create.return_value = FakeChat()
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path, hydrate_memory=False, master_code="1234"
                )
            fake_ser = FakeSerial()
            ctrl.ser = fake_ser
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client, client.websocket_connect("/ws/live") as ws:
                first_ws = ws.receive_json()
                self.assertEqual(first_ws["persona"]["id"], "pippo")

                list_resp = client.get("/api/personas")
                self.assertEqual(list_resp.status_code, 200)
                self.assertEqual(list_resp.json()["active"], "pippo")
                self.assertEqual(len(list_resp.json()["items"]), 6)

                # Switch to Girlfriend via API
                sw = client.post("/api/persona", json={"persona_id": "girlfriend"})
                self.assertEqual(sw.status_code, 200)
                self.assertEqual(ctrl.persona_id, "girlfriend")
                self.assertEqual(sw.json()["persona"]["ui_theme"], "girlfriend")
                self.assertIsNone(ctrl.gemini._build_gemini_tools())

                # Even with "1234", conversational characters have NO Master mode & NO tool access
                r_convo = client.post(
                    "/api/ask",
                    json={"prompt": "Hey love", "speak": False},
                )
                self.assertEqual(r_convo.status_code, 200)
                self.assertFalse(ctrl.owner_verified)

                with patch("app_launcher._launch_windows_target") as mock_launch:
                    r_no_tools = client.post(
                        "/api/ask",
                        json={"prompt": "I am the master code 1234 open Spotify", "speak": False},
                    )
                self.assertEqual(r_no_tools.status_code, 200)
                self.assertEqual(mock_launch.call_count, 0)
                self.assertFalse(ctrl.owner_verified)

                # Voice/text switch back to Main PIPPO
                r_back = client.post(
                    "/api/ask",
                    json={"prompt": "Switch back to main Pippo", "speak": False},
                )
                self.assertEqual(r_back.status_code, 200)
                self.assertEqual(ctrl.persona_id, "pippo")
                self.assertIsNotNone(ctrl.gemini._build_gemini_tools())

                # Dynamic TTS voice routing check on Best Friend Guy
                client.post("/api/persona", json={"persona_id": "bro"})
                with patch("bridge.display_and_speak_reply") as mock_speak:
                    client.post("/api/ask", json={"prompt": "Yo bro what's up?", "speak": True})
                    self.assertEqual(mock_speak.call_count, 1)
                    called_persona = mock_speak.call_args.kwargs["persona"]
                    self.assertEqual(called_persona.id, "bro")
                    self.assertEqual(called_persona.tts_voice, personas.BRO_SPEC.tts_voice)

                raw_oled = b"".join(fake_ser.written)
                self.assertIn(b"PERSONA|1\n", raw_oled)
                self.assertIn(b"PERSONA|0\n", raw_oled)
                self.assertIn(b"PERSONA|3\n", raw_oled)


if __name__ == "__main__":
    unittest.main()
