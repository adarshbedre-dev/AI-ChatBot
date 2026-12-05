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
                mock_oled.assert_called_once_with(mock_ser, "LED", "ON", preserve_tabs=False)

    def test_screen_vision_detection(self) -> None:
        self.assertTrue(bridge.VoiceAssistantController._needs_screen_vision("what's wrong in the code"))
        self.assertTrue(bridge.VoiceAssistantController._needs_screen_vision("look at my screen"))
        self.assertFalse(bridge.VoiceAssistantController._needs_screen_vision("tell me a joke"))

    def test_laptop_mode_module_ready(self) -> None:
        self.assertTrue(callable(laptop_mode.main))


if __name__ == "__main__":
    unittest.main()
