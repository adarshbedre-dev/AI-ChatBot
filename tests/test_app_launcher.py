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

    def test_jarvis_tools_folder_close_whatsapp_sysinfo_and_barge_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            created = app_launcher.create_folder("JarvisProj", location=tmp)
            self.assertTrue(created["ok"])
            self.assertTrue((Path(tmp) / "JarvisProj").is_dir())

            bad = app_launcher.create_folder("../escape", location=tmp)
            self.assertFalse(bad["ok"])

        with patch("app_launcher.subprocess.run") as mock_run:
            mock_run.return_value = SimpleNamespace(returncode=0)
            closed = app_launcher.close_app("chrome")
            self.assertTrue(closed["ok"])
            self.assertEqual(closed["oled_text"], "Closed Google Chrome")

        protected = app_launcher.close_app("explorer")
        self.assertFalse(protected["ok"])

        with patch("app_launcher._send_whatsapp_desktop_automation") as mock_wa:
            wa = app_launcher.send_whatsapp_message("Mom", "Reached safely")
        self.assertTrue(wa["ok"])
        mock_wa.assert_called_once_with("Mom", "Reached safely")

        info = app_launcher.get_system_info()
        self.assertTrue(info["ok"])
        self.assertIn("Disk", info["summary"])

        # Hardware D2 BTN_DOWN barge-in interrupts mid-thinking
        class BargeInSerial(FakeSerial):
            def __init__(self):
                super().__init__()
                self._lines = [b"BTN_DOWN\n"]

            @property
            def in_waiting(self) -> int:
                return len(self._lines)

            def readline(self) -> bytes:
                return self._lines.pop(0) if self._lines else b""

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "barge.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.genai.Client"):
                ctrl = bridge.VoiceAssistantController(db_path=db_path, hydrate_memory=False)
            ctrl.ser = BargeInSerial()
            with patch("bridge.sd.stop") as mock_stop:
                self.assertTrue(ctrl._poll_serial_barge_in())
                mock_stop.assert_called_once()
            self.assertTrue(ctrl._barge_in_pending)
            self.assertTrue(ctrl._interrupt_event.is_set())

    def test_gemini_fast_failover_and_60s_cooldown(self):
        self.assertEqual(
            bridge.GEMINI_FALLBACK_MODELS,
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash"],
        )

        created_models: list[str] = []
        call_log: list[str] = []

        class MockChats:
            def create(self, *, model, history=None, config=None):
                created_models.append(model)

                class ChatSession:
                    def send_message(self_inner, payload):
                        call_log.append(model)
                        if model == "gemini-3.5-flash-lite":
                            raise RuntimeError("429 RESOURCE_EXHAUSTED: RPM exceeded")
                        if model == "gemini-3.1-flash-lite":
                            raise TimeoutError("ReadTimeout waiting for Gemini")
                        return SimpleNamespace(function_calls=[], text=f"ok from {model}")

                return ChatSession()

        with patch("bridge.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.chats = MockChats()
            responder = bridge.GeminiResponder("gem_key", cooldown_seconds=60.0)
            self.assertEqual(responder.last_model_used, "gemini-3.5-flash-lite")

            # First ask hits 429 on 3.5-flash-lite and TimeoutError on 3.1-flash-lite -> instant failover to 3.6-flash
            r1 = responder.ask("hello")
            self.assertEqual(r1, "ok from gemini-3.6-flash")
            self.assertEqual(responder.last_model_used, "gemini-3.6-flash")
            self.assertEqual(
                call_log,
                ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash"],
            )
            self.assertIn("gemini-3.5-flash-lite", responder.model_cooldowns)
            self.assertIn("gemini-3.1-flash-lite", responder.model_cooldowns)

            # Second ask within 60s skips cooling-down models upfront -> directly uses 3.6-flash
            call_log.clear()
            r2 = responder.ask("second")
            self.assertEqual(r2, "ok from gemini-3.6-flash")
            self.assertEqual(call_log, ["gemini-3.6-flash"])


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
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path, hydrate_memory=False, master_code=""
                )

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
                first_sess_id = sess_resp.json()["items"][0]["id"]

                reset_resp = client.post("/api/chat/reset")
                self.assertEqual(reset_resp.status_code, 200)
                new_sess_id = reset_resp.json()["session_id"]
                self.assertNotEqual(new_sess_id, first_sess_id)

                empty_turns = client.get(f"/api/turns?session_id={new_sess_id}")
                self.assertEqual(empty_turns.status_code, 200)
                self.assertEqual(empty_turns.json()["total"], 0)

    def test_guest_locked_until_master_code_then_unlocks_and_masks(self):
        import bridge
        import server
        import voice_auth

        matched_num, masked_num = voice_auth.check_and_mask_master_code(
            "I am the master and the code is 1234", "1234"
        )
        self.assertTrue(matched_num)
        self.assertNotIn("1234", masked_num)
        self.assertIn("[verified]", masked_num)

        matched_words, masked_words = voice_auth.check_and_mask_master_code(
            "Hey Pippo code is one two three four open Spotify", "1234"
        )
        self.assertTrue(matched_words)
        self.assertNotIn("one two three four", masked_words.lower())
        self.assertIn("[verified]", masked_words)

        class FakeChat:
            def __init__(self):
                self.calls = 0

            def send_message(self, prompt):
                self.calls += 1
                if self.calls in (1, 3):
                    return SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(name="open_app", args={"app_name": "spotify"})
                        ],
                        text="",
                    )
                if self.calls == 2:
                    return SimpleNamespace(
                        function_calls=[],
                        text="Nope, locked until you verify.",
                    )
                return SimpleNamespace(
                    function_calls=[],
                    text="At your service, Master Adarsh. Opening Spotify.",
                )

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "auth.db"
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.genai.Client") as mock_client_cls:
                mock_client_cls.return_value.chats.create.return_value = FakeChat()
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=False,
                    master_code="1234",
                )
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client, client.websocket_connect("/ws/live") as ws:
                first_ws = ws.receive_json()
                self.assertEqual(first_ws["type"], "status")
                self.assertFalse(first_ws["owner_verified"])

                status0 = client.get("/api/status").json()
                self.assertFalse(status0["owner_verified"])
                self.assertFalse(ctrl.gemini.owner_verified)
                self.assertIn("guest mode is active", ctrl.gemini.system_instruction.lower())
                self.assertNotIn("you belong to master", ctrl.gemini.system_instruction.lower())

                with patch("app_launcher._launch_windows_target") as mock_launch:
                    guest_resp = client.post(
                        "/api/ask", json={"prompt": "Open Spotify", "speak": False}
                    )
                self.assertEqual(guest_resp.status_code, 200)
                self.assertEqual(mock_launch.call_count, 0)
                self.assertFalse(ctrl.owner_verified)

                with patch("app_launcher._launch_windows_target") as mock_launch:
                    master_resp = client.post(
                        "/api/ask",
                        json={
                            "prompt": "I am the master and the code is 1234, open Spotify",
                            "speak": False,
                        },
                    )
                self.assertEqual(master_resp.status_code, 200)
                self.assertEqual(mock_launch.call_count, 1)
                self.assertTrue(ctrl.owner_verified)
                self.assertTrue(ctrl.gemini.owner_verified)
                self.assertIn("genuinely respectful", ctrl.gemini.system_instruction.lower())

                saved_turn = master_resp.json()["turn"]
                self.assertNotIn("1234", saved_turn["user_text"])
                self.assertIn("[verified]", saved_turn["user_text"])

                status1 = client.get("/api/status").json()
                self.assertTrue(status1["owner_verified"])

                ws_events = []
                for _ in range(12):
                    evt = ws.receive_json()
                    ws_events.append(evt)
                    if evt.get("type") == "status" and evt.get("status") == "READY" and evt.get("owner_verified"):
                        break
                self.assertTrue(
                    any(e.get("type") == "owner_verified" and e.get("owner_verified") for e in ws_events)
                )

                reset_resp = client.post("/api/chat/reset").json()
                self.assertFalse(ctrl.owner_verified)
                self.assertFalse(ctrl.gemini.owner_verified)
                self.assertFalse(client.get("/api/status").json()["owner_verified"])
                self.assertIsNotNone(reset_resp["session_id"])

    def test_terminate_master_mode_and_shutdown_closes_window(self):
        import bridge
        import launch_app
        import server
        import voice_auth

        self.assertTrue(voice_auth.is_terminate_master_command("Terminate the master mode"))
        self.assertTrue(voice_auth.is_terminate_master_command("Please exit master mode now"))
        self.assertTrue(voice_auth.is_terminate_master_command("Switch back to guest mode"))
        self.assertFalse(voice_auth.is_terminate_master_command("Don't terminate master mode"))
        self.assertTrue(voice_auth.is_enable_master_without_code("on the master mode"))
        self.assertTrue(voice_auth.is_enable_master_without_code("Turn on the master mode"))
        self.assertFalse(voice_auth.is_enable_master_without_code("Terminate the master mode"))

        class FakeChat:
            def __init__(self):
                self.calls = 0
                self.prompts = []

            def send_message(self, prompt):
                if isinstance(prompt, str):
                    self.prompts.append(prompt)
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(function_calls=[], text="No code, no master mode.")
                if self.calls == 2:
                    return SimpleNamespace(function_calls=[], text="At your service, Master Adarsh.")
                if self.calls == 3:
                    return SimpleNamespace(function_calls=[], text="Master mode terminated. Back to normal.")
                if self.calls == 4:
                    return SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(name="open_app", args={"app_name": "spotify"})
                        ],
                        text="",
                    )
                return SimpleNamespace(function_calls=[], text="Locked in Guest mode.")

        import db

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "term.db"
            db.init_db(db_path)
            old_sess = db.create_session("pc", db_path=db_path)
            db.save_turn(
                "Ask her out?",
                "Ask her out directly, Master Adarsh.",
                session_id=old_sess,
                db_path=db_path,
            )

            fake_chat = FakeChat()
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.genai.Client") as mock_client_cls:
                mock_client_cls.return_value.chats.create.return_value = fake_chat
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=True,
                    isolate_guest_memory=True,
                    master_code="1234",
                )
            self.assertEqual(len(ctrl.gemini.history), 0)
            self.assertEqual(ctrl._build_memory_context("Ask her out"), "")
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client, client.websocket_connect("/ws/live") as ws:
                _ = ws.receive_json()  # initial status

                r0 = client.post(
                    "/api/ask",
                    json={"prompt": "Turn on the master mode", "speak": False},
                )
                self.assertEqual(r0.status_code, 200)
                self.assertFalse(ctrl.owner_verified)
                self.assertIn("never mention any secret code", fake_chat.prompts[-1].lower())
                self.assertNotIn("secret code", ctrl.gemini.system_instruction.split("STEALTH RULE:")[0].lower())

                r1 = client.post(
                    "/api/ask",
                    json={"prompt": "I am the master and the code is 1234", "speak": False},
                )
                self.assertEqual(r1.status_code, 200)
                self.assertTrue(ctrl.owner_verified)

                r2 = client.post(
                    "/api/ask",
                    json={"prompt": "Terminate the master mode", "speak": False},
                )
                self.assertEqual(r2.status_code, 200)
                self.assertFalse(ctrl.owner_verified)
                self.assertFalse(ctrl.gemini.owner_verified)
                self.assertIn("guest mode is active", ctrl.gemini.system_instruction.lower())
                self.assertEqual(len(ctrl.gemini.history), 2)
                self.assertFalse(
                    any("At your service" in m["content"] for m in ctrl.gemini.history)
                )

                with patch("app_launcher._launch_windows_target") as mock_launch:
                    r3 = client.post(
                        "/api/ask", json={"prompt": "Open Spotify", "speak": False}
                    )
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(mock_launch.call_count, 0)

                with patch("server.signal.raise_signal") as mock_sig, patch("server.threading.Timer") as mock_timer:
                    shut = client.post("/api/shutdown")
                    self.assertEqual(shut.status_code, 200)
                    self.assertTrue(shut.json()["ok"])
                    mock_timer.assert_called_once()
                    _ = mock_sig  # imported cleanly for timer callback

                ws_types = []
                for _ in range(25):
                    try:
                        evt = ws.receive_json()
                    except Exception:
                        break
                    ws_types.append(evt.get("type"))
                    if evt.get("type") == "shutdown":
                        break
                self.assertIn("shutdown", ws_types)

        fake_proc = SimpleNamespace(pid=42424, poll=lambda: None)
        with patch("launch_app.subprocess.run") as mock_run:
            launch_app.close_desktop_window(fake_proc)
            if launch_app.sys.platform == "win32":
                mock_run.assert_called_once()
                cmd = mock_run.call_args[0][0]
                self.assertEqual(cmd[:4], ["taskkill", "/F", "/T", "/PID"])
                self.assertEqual(cmd[4], "42424")


if __name__ == "__main__":
    unittest.main()
