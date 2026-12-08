import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app_launcher
import bridge
import laptop_mode
import pippo_life


class NewFeaturesTests(unittest.TestCase):
    def test_clock_in_catalog_and_search_website_chatgpt(self) -> None:
        self.assertIn("clock", app_launcher.APP_CATALOG)
        self.assertEqual(app_launcher.resolve_app_key("stopwatch"), "clock")
        self.assertEqual(app_launcher.resolve_app_key("timer"), "clock")

        with patch("app_launcher.webbrowser.open") as mock_open:
            res = app_launcher.search_website("chatgpt", "explain recursion simply")
        self.assertTrue(res["ok"])
        self.assertIn("https://chatgpt.com/?q=explain%20recursion%20simply", res["url"])
        mock_open.assert_called_once()

    def test_send_email_draft_fallback_when_no_smtp(self) -> None:
        with patch.dict(os.environ, {"SMTP_USER": "", "SMTP_PASSWORD": ""}, clear=False):
            with patch("app_launcher.webbrowser.open") as mock_open:
                res = app_launcher.send_email(
                    "test@example.com",
                    "Hello",
                    "Test body",
                )
        self.assertTrue(res["ok"])
        self.assertIn("Gmail", res["summary"])
        mock_open.assert_called_once()

    def test_led_control_with_and_without_serial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test", "GEMINI_API_KEY": "AIza_test"}, clear=False):
                ctrl = bridge.VoiceAssistantController(db_path=db_path, master_code="")
                res_no_ser = ctrl._execute_tool("led_control", {"state": "on"})
                self.assertFalse(res_no_ser["ok"])

                mock_ser = MagicMock()
                mock_ser.is_open = True
                ctrl.ser = mock_ser
                with patch("bridge.send_oled") as mock_oled:
                    res_on = ctrl._execute_tool("led_control", {"state": "on"})
                self.assertTrue(res_on["ok"])
                mock_oled.assert_called_once_with(mock_ser, "LED", "MASK:1111", preserve_tabs=False)

                with patch("bridge.send_oled") as mock_oled2:
                    res_except_blue = ctrl._execute_tool(
                        "led_control", {"leds": ["all"], "exclude": ["blue"], "state": "on"}
                    )
                self.assertTrue(res_except_blue["ok"])
                mock_oled2.assert_called_once_with(mock_ser, "LED", "MASK:1101", preserve_tabs=False)

                with patch("bridge.send_oled") as mock_oled3:
                    res_green_only = ctrl._execute_tool(
                        "led_control", {"leds": ["green"], "state": "on"}
                    )
                self.assertTrue(res_green_only["ok"])
                mock_oled3.assert_called_once_with(mock_ser, "LED", "MASK:1000", preserve_tabs=False)

                with patch("bridge.send_oled") as mock_oled4:
                    res_mood = ctrl._execute_tool("set_emotion", {"emotion": "jealous"})
                self.assertTrue(res_mood["ok"])
                mock_oled4.assert_called_once_with(mock_ser, "MOOD", "JEALOUS", preserve_tabs=False)

    def test_pippo_life_state_emotions_and_boundaries(self) -> None:
        life = pippo_life.PippoLifeState()
        rude_snap = life.update_from_interaction("you are my slave, shut up and do it now", had_actions=True)
        self.assertEqual(rude_snap["mood"], "annoyed")
        self.assertLess(rude_snap["warmth"], 65)

        kind_snap = life.update_from_interaction("please help me buddy, thank you!", had_actions=False)
        self.assertIn(kind_snap["mood"], {"content", "excited"})
        self.assertGreater(kind_snap["warmth"], rude_snap["warmth"])

        jealous_snap = life.update_from_interaction("I was talking to another girl and Siri", had_actions=False)
        self.assertEqual(jealous_snap["mood"], "jealous")

        sad_snap = life.update_from_interaction("I feel so lonely and sad today", had_actions=False)
        self.assertEqual(sad_snap["mood"], "sad")

    def test_pippo_stt_normalization(self) -> None:
        norm = bridge.VoiceAssistantController._normalize_pippo_transcript
        self.assertEqual(norm("hey people open spotify"), "hey Pippo open spotify")
        self.assertEqual(norm("People, what's the time"), "Pippo, what's the time")
        self.assertEqual(norm("back to people"), "back to Pippo")
        self.assertEqual(norm("how many people live in India"), "how many people live in India")

    def test_screen_vision_detection(self) -> None:
        self.assertTrue(bridge.VoiceAssistantController._needs_screen_vision("what's wrong in the code"))
        self.assertTrue(bridge.VoiceAssistantController._needs_screen_vision("look at my screen"))
        self.assertFalse(bridge.VoiceAssistantController._needs_screen_vision("tell me a joke"))

    def test_laptop_mode_module_ready(self) -> None:
        self.assertTrue(callable(laptop_mode.main))


if __name__ == "__main__":
    unittest.main()
