from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


class PersonaTests(unittest.TestCase):
    def test_persona_registry_exam_and_hidden_gating(self):
        import personas
        import voice_auth

        public_items = personas.list_personas_public(include_hidden=False)
        self.assertEqual([item["id"] for item in public_items], ["pippo", "exam"])

        all_items = personas.list_personas_public(include_hidden=True)
        self.assertEqual(
            [item["id"] for item in all_items],
            ["pippo", "exam", "girlfriend", "tsundere", "bro", "mature", "coach"],
        )

        self.assertTrue(personas.get_persona("pippo").supports_tools)
        self.assertTrue(personas.get_persona("pippo").supports_master_mode)
        self.assertTrue(personas.get_persona("exam").supports_tools)
        self.assertTrue(personas.get_persona("exam").supports_master_mode)
        self.assertFalse(personas.get_persona("exam").hidden_by_default)

        self.assertEqual(personas.GIRLFRIEND_SPEC.tts_voice, "en-US-JennyNeural")
        self.assertEqual(personas.GIRLFRIEND_SPEC.tts_pitch, "+20Hz")
        self.assertIn("maximum 12 words", personas.GIRLFRIEND_SPEC.system_prompt.lower())
        self.assertEqual(personas.MATURE_SPEC.tts_voice, "en-US-ChristopherNeural")
        self.assertEqual(personas.MATURE_SPEC.tts_pitch, "-14Hz")
        for pid in ("girlfriend", "tsundere", "bro", "mature", "coach"):
            spec = personas.get_persona(pid)
            self.assertFalse(spec.supports_tools)
            self.assertFalse(spec.supports_master_mode)
            self.assertTrue(spec.hidden_by_default)

        # Without allow_hidden, extra personalities cannot be voice-triggered
        self.assertEqual(personas.match_persona_switch_command("Switch to exam mode"), "exam")
        self.assertIsNone(personas.match_persona_switch_command("Switch to girlfriend mode", allow_hidden=False))
        self.assertEqual(personas.match_persona_switch_command("Switch to girlfriend mode", allow_hidden=True), "girlfriend")
        self.assertEqual(personas.match_persona_switch_command("Go back to main Pippo"), "pippo")

        self.assertTrue(voice_auth.is_open_extra_personas_command("open other personalities"))
        self.assertTrue(voice_auth.is_open_extra_personas_command("show other personalities"))
        self.assertTrue(voice_auth.is_hide_extra_personas_command("hide other personalities"))

    def test_exam_mode_and_hidden_persona_unlock_flow(self):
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
                    return SimpleNamespace(function_calls=[], text="Good afternoon professors, PIPPO ready!")
                if self.calls == 2:
                    return SimpleNamespace(function_calls=[], text="Not sure what you mean.")
                if self.calls == 3:
                    return SimpleNamespace(function_calls=[], text="At your service, Master Adarsh.")
                if self.calls == 4:
                    return SimpleNamespace(function_calls=[], text="Other personalities unlocked.")
                if self.calls == 5:
                    return SimpleNamespace(
                        function_calls=[SimpleNamespace(name="open_app", args={"app_name": "spotify"})],
                        text="Ask Pippo for Spotify, babe.",
                    )
                if self.calls == 6:
                    return SimpleNamespace(function_calls=[], text="Pippo is back.")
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
                self.assertFalse(first_ws["extra_personas_unlocked"])

                list_resp = client.get("/api/personas")
                self.assertEqual(list_resp.status_code, 200)
                self.assertFalse(list_resp.json()["extra_unlocked"])
                self.assertEqual(len(list_resp.json()["items"]), 7)

                # Switch to Exam Mode (always visible & professor-ready)
                sw_exam = client.post("/api/persona", json={"persona_id": "exam"})
                self.assertEqual(sw_exam.status_code, 200)
                self.assertEqual(ctrl.persona_id, "exam")
                self.assertIn("academic evaluation mode", ctrl.gemini.system_instruction.lower())
                r_exam = client.post("/api/ask", json={"prompt": "Introduce yourself", "speak": False})
                self.assertEqual(r_exam.status_code, 200)

                # Hidden personalities are blocked via API & voice in Guest mode
                blocked = client.post("/api/persona", json={"persona_id": "girlfriend"})
                self.assertEqual(blocked.status_code, 400)
                client.post("/api/ask", json={"prompt": "Switch to girlfriend mode", "speak": False})
                self.assertEqual(ctrl.persona_id, "exam")

                # Switch back to PIPPO & unlock Master mode with 1234
                client.post("/api/persona", json={"persona_id": "pippo"})
                client.post("/api/ask", json={"prompt": "code 1234", "speak": False})
                self.assertTrue(ctrl.owner_verified)
                self.assertFalse(ctrl.extra_personas_unlocked)

                # Still hidden in Master mode until explicit "open other personalities" command
                blocked_m = client.post("/api/persona", json={"persona_id": "girlfriend"})
                self.assertEqual(blocked_m.status_code, 400)

                # Unlock hidden personalities inside Master mode
                r_open = client.post("/api/ask", json={"prompt": "open other personalities", "speak": False})
                self.assertEqual(r_open.status_code, 200)
                self.assertTrue(ctrl.extra_personas_unlocked)
                self.assertTrue(client.get("/api/personas").json()["extra_unlocked"])

                # Now Girlfriend is accessible, loyal strictly to Adarsh, and conversation-only
                sw_gf = client.post("/api/persona", json={"persona_id": "girlfriend"})
                self.assertEqual(sw_gf.status_code, 200)
                self.assertEqual(ctrl.persona_id, "girlfriend")
                self.assertIn("only with adarsh", ctrl.gemini.system_instruction.lower())
                self.assertIsNone(ctrl.gemini._build_gemini_tools())

                with patch("app_launcher._launch_windows_target") as mock_launch:
                    client.post("/api/ask", json={"prompt": "Open Spotify", "speak": False})
                self.assertEqual(mock_launch.call_count, 0)

                # Switch from Girlfriend directly to another personality via natural command
                client.post("/api/ask", json={"prompt": "Call tsundere", "speak": False})
                self.assertEqual(ctrl.persona_id, "tsundere")
                client.post("/api/ask", json={"prompt": "Talk to bro", "speak": False})
                self.assertEqual(ctrl.persona_id, "bro")

                # Switch back to Main PIPPO
                client.post("/api/ask", json={"prompt": "Switch back to main Pippo", "speak": False})
                self.assertEqual(ctrl.persona_id, "pippo")
                self.assertIsNotNone(ctrl.gemini._build_gemini_tools())

                # Dynamic TTS voice check on Best Friend Guy
                client.post("/api/persona", json={"persona_id": "bro"})
                with patch("bridge.display_and_speak_reply") as mock_speak:
                    client.post("/api/ask", json={"prompt": "Yo bro", "speak": True})
                    self.assertEqual(mock_speak.call_count, 1)
                    called_persona = mock_speak.call_args.kwargs["persona"]
                    self.assertEqual(called_persona.id, "bro")
                    self.assertEqual(called_persona.tts_voice, personas.BRO_SPEC.tts_voice)

                raw_oled = b"".join(fake_ser.written)
                self.assertIn(b"PERSONA|6\n", raw_oled)
                self.assertIn(b"PERSONA|1\n", raw_oled)
                self.assertIn(b"PERSONA|0\n", raw_oled)
                self.assertIn(b"PERSONA|3\n", raw_oled)


if __name__ == "__main__":
    unittest.main()
