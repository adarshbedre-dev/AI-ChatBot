import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import bridge
import db
import server


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "mem.db"
        db.init_db(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_recent_turns_and_relevant_recall(self):
        old_turn = db.save_turn(
            "My Wi-Fi password is blue-falcon-42",
            "Got it, I will remember that.",
            starred=True,
            tags="wifi,home",
            db_path=self.db_path,
        )
        t2 = db.save_turn("Tell me a joke", "Why did the robot smile?", db_path=self.db_path)
        t3 = db.save_turn("What is 5 plus 5?", "Ten.", db_path=self.db_path)

        recent = db.get_recent_turns(limit=2, db_path=self.db_path)
        self.assertEqual([t["id"] for t in recent], [t2["id"], t3["id"]])

        recalled = db.search_relevant_turns(
            "What was my wifi password?",
            limit=3,
            exclude_ids={t2["id"], t3["id"]},
            db_path=self.db_path,
        )
        self.assertEqual([t["id"] for t in recalled], [old_turn["id"]])

    def test_controller_hydrates_recent_and_recalls_older_memory(self):
        old = db.save_turn(
            "Remember my Raspberry Pi IP is 192.168.1.55",
            "Saved that Pi IP.",
            db_path=self.db_path,
        )
        db.save_turn("Hello", "Hi there!", db_path=self.db_path)
        db.save_turn("How are you?", "Doing great!", db_path=self.db_path)

        with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls, patch.object(
            bridge, "MEMORY_TURNS", 2
        ):
            mock_gem = mock_gem_cls.return_value
            mock_gem.last_model_used = "gemini-3.5-flash-lite"
            mock_gem.loaded_turn_ids = set()
            mock_gem.ask.return_value = "Your Raspberry Pi IP is 192.168.1.55."

            def _record_loaded(turns):
                mock_gem.loaded_turn_ids = {t["id"] for t in turns}

            mock_gem.load_history.side_effect = _record_loaded

            ctrl = bridge.VoiceAssistantController(db_path=self.db_path, hydrate_memory=True)
            self.assertEqual(mock_gem.load_history.call_count, 1)
            loaded_arg = mock_gem.load_history.call_args[0][0]
            self.assertEqual(len(loaded_arg), 2)
            self.assertNotIn(old["id"], mock_gem.loaded_turn_ids)

            ctrl.ask_text("What is my Raspberry Pi IP?", speak=False)
            mem_ctx = mock_gem.ask.call_args.kwargs["memory_context"]
            self.assertIn("192.168.1.55", mem_ctx)


class ServerApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "api.db"

        with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls:
            mock_gem = mock_gem_cls.return_value
            mock_gem.last_model_used = "gemini-3.5-flash-lite"
            mock_gem.loaded_turn_ids = set()
            mock_gem.ask.return_value = "Sure, I saved that!"
            self.mock_gem = mock_gem
            self.ctrl = bridge.VoiceAssistantController(
                db_path=self.db_path, hydrate_memory=False
            )

        self.app = server.create_app(
            db_path=self.db_path,
            controller=self.ctrl,
            start_bridge=False,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_rest_and_websocket_lifecycle(self):
        with TestClient(self.app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json()["ok"])

            status = client.get("/api/status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json()["llm_model"], "gemini-3.5-flash-lite")

            with client.websocket_connect("/ws/live") as ws:
                init_msg = ws.receive_json()
                self.assertEqual(init_msg["type"], "status")

                ws.send_text("ping")
                self.assertEqual(ws.receive_json(), {"type": "pong"})

                ask_resp = client.post(
                    "/api/ask", json={"prompt": "Save note alpha", "speak": False}
                )
                self.assertEqual(ask_resp.status_code, 200)
                turn = ask_resp.json()["turn"]
                self.assertEqual(turn["user_text"], "Save note alpha")

                received_types = []
                for _ in range(5):
                    evt = ws.receive_json()
                    received_types.append(evt["type"])
                    if evt["type"] == "turn":
                        self.assertEqual(evt["turn"]["id"], turn["id"])
                        break
                self.assertIn("turn", received_types)

            turns_resp = client.get("/api/turns", params={"q": "alpha"})
            self.assertEqual(turns_resp.status_code, 200)
            self.assertEqual(turns_resp.json()["total"], 1)

            patch_resp = client.patch(
                f"/api/turns/{turn['id']}",
                json={"starred": True, "tags": "important", "note": "Keep this"},
            )
            self.assertEqual(patch_resp.status_code, 200)
            self.assertTrue(patch_resp.json()["turn"]["starred"])

            exp_json = client.get("/api/export", params={"format": "json", "starred": True})
            self.assertEqual(exp_json.status_code, 200)
            self.assertEqual(len(json.loads(exp_json.text)), 1)

            exp_csv = client.get("/api/export", params={"format": "csv"})
            self.assertEqual(exp_csv.status_code, 200)
            self.assertIn("Save note alpha", exp_csv.text)

            reset_resp = client.post("/api/chat/reset")
            self.assertEqual(reset_resp.status_code, 200)
            self.mock_gem.reset_history.assert_called_once()

            del_resp = client.delete(f"/api/turns/{turn['id']}")
            self.assertEqual(del_resp.status_code, 200)
            self.assertEqual(client.patch(f"/api/turns/{turn['id']}", json={"starred": False}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
