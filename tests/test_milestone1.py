import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bridge
import db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_assistant.db"
        db.init_db(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_session_and_turn_crud_search_and_export(self):
        sid = db.create_session("test-host", "COM11", db_path=self.db_path)
        db.update_session_port(sid, "COM12", db_path=self.db_path)

        t1 = db.save_turn(
            "What is Python?",
            "Python is a popular programming language.",
            session_id=sid,
            source="voice",
            stt_model="whisper-large-v3-turbo",
            llm_model="gemini-3.5-flash-lite",
            latency_ms=850,
            db_path=self.db_path,
        )
        t2 = db.save_turn(
            "Remind me Pi IP",
            "Use raspberrypi.local port 8000.",
            session_id=sid,
            source="desktop",
            llm_model="openai/gpt-oss-20b",
            latency_ms=420,
            tags="pi3,network",
            db_path=self.db_path,
        )

        self.assertEqual(db.count_turns(db_path=self.db_path), 2)
        self.assertEqual(len(db.list_turns(query="raspberrypi", db_path=self.db_path)), 1)
        self.assertEqual(len(db.list_turns(source="desktop", db_path=self.db_path)), 1)

        updated = db.update_turn(
            t2["id"], starred=True, tags="pi3,setup", note="Default port", db_path=self.db_path
        )
        self.assertIsNotNone(updated)
        self.assertTrue(updated["starred"])
        self.assertEqual(updated["tags"], "pi3,setup")
        self.assertEqual(updated["note"], "Default port")

        starred = db.list_turns(starred_only=True, db_path=self.db_path)
        self.assertEqual([r["id"] for r in starred], [t2["id"]])

        exported_json = json.loads(db.export_turns("json", starred_only=True, db_path=self.db_path))
        self.assertEqual(len(exported_json), 1)
        self.assertEqual(exported_json[0]["note"], "Default port")

        exported_csv = db.export_turns("csv", db_path=self.db_path)
        rows = list(csv.DictReader(io.StringIO(exported_csv)))
        self.assertEqual(len(rows), 2)

        self.assertTrue(db.delete_turn(t1["id"], db_path=self.db_path))
        self.assertIsNone(db.get_turn(t1["id"], db_path=self.db_path))
        self.assertEqual(db.count_turns(db_path=self.db_path), 1)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "ctrl.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_ask_text_saves_turn_and_emits_events(self):
        events: list[dict] = []
        with patch("bridge.load_api_keys", return_value=("gsk_test", "gem_test")), patch(
            "bridge.Groq"
        ), patch("bridge.GeminiResponder") as mock_gem_cls:
            mock_gem = mock_gem_cls.return_value
            mock_gem.last_model_used = "gemini-3.5-flash-lite"
            mock_gem.ask.return_value = "Hello from Emo!"

            ctrl = bridge.VoiceAssistantController(
                db_path=self.db_path, on_event=events.append
            )
            turn = ctrl.ask_text("Hi Emo", speak=False, source="desktop")

        self.assertEqual(turn["user_text"], "Hi Emo")
        self.assertEqual(turn["ai_reply"], "Hello from Emo!")
        self.assertEqual(turn["source"], "desktop")
        self.assertEqual(db.count_turns(db_path=self.db_path), 1)

        event_types = [e["type"] for e in events]
        self.assertIn("turn", event_types)
        statuses = [e["status"] for e in events if e["type"] == "status"]
        self.assertEqual(statuses, ["THINKING", "SPEAKING", "READY"])


if __name__ == "__main__":
    unittest.main()
