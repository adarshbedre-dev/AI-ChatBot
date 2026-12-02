import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import bridge
import server
import spotify_assistant


class FakeSerial:
    def __init__(self, lines: list[bytes] | None = None):
        self.port = "COM11"
        self.is_open = True
        self.written: list[bytes] = []
        self._lines = list(lines or [])

    @property
    def in_waiting(self) -> int:
        return len(self._lines)

    def readline(self) -> bytes:
        return self._lines.pop(0) if self._lines else b""

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def flush(self) -> None:
        pass

    def reset_input_buffer(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


class SpotifyControllerTests(unittest.TestCase):
    def test_auto_pause_and_resume_respects_playing_state(self):
        ctrl = spotify_assistant.SpotifyDesktopController()

        with patch(
            "spotify_assistant._run_winrt_smtc_command",
            side_effect=[(True, "paused"), (True, "resumed")],
        ) as mock_cmd:
            self.assertTrue(ctrl.pause_if_playing())
            self.assertTrue(ctrl.paused_by_pippo)
            self.assertTrue(ctrl.resume_if_paused())
            self.assertFalse(ctrl.paused_by_pippo)
            # Second resume call should do nothing
            self.assertFalse(ctrl.resume_if_paused())

        self.assertEqual(mock_cmd.call_count, 2)

        with patch(
            "spotify_assistant._run_winrt_smtc_command",
            return_value=(False, "not_playing"),
        ):
            self.assertFalse(ctrl.pause_if_playing())
            self.assertFalse(ctrl.paused_by_pippo)

    def test_explicit_pause_clears_pippo_resume_flag(self):
        ctrl = spotify_assistant.SpotifyDesktopController()
        with patch(
            "spotify_assistant._run_winrt_smtc_command",
            side_effect=[(True, "paused"), (True, "paused")],
        ), patch(
            "spotify_assistant._read_winrt_smtc_snapshot",
            return_value={
                "status": "paused",
                "song": "BLUE",
                "singer": "Billie Eilish",
                "album": "HIT ME HARD AND SOFT",
                "poster_url": "data:image/png;base64,AAA",
                "app_id": spotify_assistant.SPOTIFY_APP_AUMID,
                "paused_by_pippo": False,
            },
        ):
            ctrl.pause_if_playing()
            self.assertTrue(ctrl.paused_by_pippo)
            ctrl.control_playback("pause")
            self.assertFalse(ctrl.paused_by_pippo)
            self.assertFalse(ctrl.resume_if_paused())

    def test_play_song_launches_spotify_and_returns_now_playing(self):
        ctrl = spotify_assistant.SpotifyDesktopController()
        with patch("spotify_assistant._launch_spotify_uri") as mock_launch, patch(
            "spotify_assistant._find_spotify_hwnd", return_value=12345
        ), patch("spotify_assistant._focus_hwnd"), patch(
            "spotify_assistant._quick_search_play", return_value=True
        ), patch(
            "spotify_assistant._read_winrt_smtc_snapshot",
            return_value={
                "status": "playing",
                "song": "Believer",
                "singer": "Imagine Dragons",
                "album": "Evolve",
                "poster_url": "data:image/png;base64,BBB",
                "app_id": spotify_assistant.SPOTIFY_APP_AUMID,
                "paused_by_pippo": False,
            },
        ), patch("spotify_assistant.time.sleep"):
            res = ctrl.play_song("Believer")

        mock_launch.assert_called_once_with("spotify:search:Believer")
        self.assertTrue(res["ok"])
        self.assertTrue(res["started"])
        self.assertEqual(res["now_playing"]["song"], "Believer")
        self.assertEqual(res["now_playing"]["singer"], "Imagine Dragons")

    def test_poster_falls_back_to_itunes_when_smtc_missing(self):
        ctrl = spotify_assistant.SpotifyDesktopController()
        with patch(
            "spotify_assistant._read_winrt_smtc_snapshot",
            return_value={
                "status": "playing",
                "song": "Levitating",
                "singer": "Dua Lipa",
                "album": "Future Nostalgia",
                "poster_url": "",
                "app_id": spotify_assistant.SPOTIFY_APP_AUMID,
                "paused_by_pippo": False,
            },
        ), patch(
            "spotify_assistant.fetch_itunes_poster",
            return_value="https://is1-ssl.mzstatic.com/image/thumb/600x600bb.jpg",
        ) as mock_itunes:
            snap1 = ctrl.get_now_playing(include_poster=True)
            snap2 = ctrl.get_now_playing(include_poster=True)

        self.assertEqual(snap1["poster_url"], "https://is1-ssl.mzstatic.com/image/thumb/600x600bb.jpg")
        self.assertEqual(snap2["poster_url"], snap1["poster_url"])
        mock_itunes.assert_called_once()


class SpotifyToolIntegrationTests(unittest.TestCase):
    def test_gemini_responder_executes_tool_and_strips_poster_b64_from_prompt(self):
        captured_responses = []

        class FakeChat:
            def __init__(self):
                self.calls = 0

            def send_message(self, payload):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(name="play_spotify_song", args={"query": "BLUE"})
                        ],
                        text="",
                    )
                captured_responses.append(payload)
                return SimpleNamespace(
                    function_calls=[],
                    text="Playing BLUE by Billie Eilish on Spotify, Master.",
                )

        with patch("bridge.genai.Client") as mock_client_cls:
            mock_client_cls.return_value.chats.create.return_value = FakeChat()
            executed = []

            def fake_exec(name, args):
                executed.append((name, args))
                return {
                    "ok": True,
                    "summary": "Playing BLUE by Billie Eilish on Spotify.",
                    "now_playing": {
                        "status": "playing",
                        "song": "BLUE",
                        "singer": "Billie Eilish",
                        "poster_url": "data:image/png;base64,GIANT_BASE64",
                    },
                }

            responder = bridge.GeminiResponder("gem_test", tool_executor=fake_exec)
            reply = responder.ask("Play BLUE on Spotify")

        self.assertEqual(executed, [("play_spotify_song", {"query": "BLUE"})])
        self.assertIn("Billie Eilish", reply)
        fn_resp = captured_responses[0][0].function_response.response
        self.assertNotIn("poster_url", json.dumps(fn_resp))

    def test_voice_turn_auto_pauses_resumes_and_updates_oled_to_music(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "spot_turn.db"
            events = []
            mock_spotify = MagicMock(spec=spotify_assistant.SpotifyDesktopController)
            mock_spotify.pause_if_playing.return_value = True
            mock_spotify.resume_if_paused.return_value = True
            mock_spotify.get_now_playing.return_value = {
                "status": "playing",
                "song": "BLUE",
                "singer": "Billie Eilish",
                "album": "HIT ME HARD AND SOFT",
                "poster_url": "data:image/png;base64,ABC",
                "app_id": spotify_assistant.SPOTIFY_APP_AUMID,
                "paused_by_pippo": False,
            }

            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.GeminiResponder") as mock_gem_cls:
                mock_gem = mock_gem_cls.return_value
                mock_gem.last_model_used = "gemini-3.5-flash-lite"
                mock_gem.loaded_turn_ids = set()
                mock_gem.ask.return_value = "It is 6:50 PM."
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    on_event=events.append,
                    hydrate_memory=False,
                    spotify_controller=mock_spotify,
                )

            fake_ser = FakeSerial()
            ctrl.ser = fake_ser
            ctrl.status = "MUSIC"

            with patch("bridge.record_until_release", return_value=True), patch(
                "bridge.transcribe_audio", return_value="What time is it?"
            ), patch("bridge.display_and_speak_reply"):
                ctrl._handle_voice_turn()

            mock_spotify.pause_if_playing.assert_called_once()
            mock_spotify.resume_if_paused.assert_called_once()
            raw_out = b"".join(fake_ser.written)
            self.assertIn(b"MUSIC|BLUE\tBillie Eilish\n", raw_out)
            self.assertEqual(ctrl.status, "MUSIC")
            self.assertTrue(any(e.get("type") == "now_playing" for e in events))

    def test_spotify_api_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "spot_api.db"
            mock_spotify = MagicMock(spec=spotify_assistant.SpotifyDesktopController)
            mock_spotify.get_now_playing.return_value = {
                "status": "playing",
                "song": "Starboy",
                "singer": "The Weeknd",
                "album": "Starboy",
                "poster_url": "https://example.com/starboy.jpg",
                "app_id": spotify_assistant.SPOTIFY_APP_AUMID,
                "paused_by_pippo": False,
            }
            mock_spotify.control_playback.return_value = {
                "ok": True,
                "action": "next",
                "summary": "Skipped track.",
                "now_playing": mock_spotify.get_now_playing.return_value,
            }

            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ), patch("bridge.GeminiResponder") as mock_gem_cls:
                mock_gem_cls.return_value.last_model_used = "gemini-3.5-flash-lite"
                mock_gem_cls.return_value.loaded_turn_ids = set()
                mock_gem_cls.return_value.ask.return_value = "Hi Master!"
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=False,
                    spotify_controller=mock_spotify,
                )
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)

            with TestClient(app) as client:
                r1 = client.get("/api/spotify/now-playing")
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.json()["now_playing"]["song"], "Starboy")

                r2 = client.post("/api/spotify/control", json={"action": "next"})
                self.assertEqual(r2.status_code, 200)
                self.assertTrue(r2.json()["ok"])

                ctrl.ask_text("Hello PIPPO", speak=False)
                r3 = client.get("/api/sessions")
                self.assertEqual(r3.status_code, 200)
                sessions = r3.json()["items"]
                self.assertEqual(len(sessions), 1)
                self.assertEqual(sessions[0]["preview"], "Hello PIPPO")

    def test_skip_unpauses_and_falls_back_to_vk_when_smtc_unchanged(self):
        ctrl = spotify_assistant.SpotifyDesktopController()
        snaps = [
            {"status": "paused", "song": "Old Song", "singer": "A", "album": "", "poster_url": "", "app_id": "", "paused_by_pippo": False},
            {"status": "paused", "song": "Old Song", "singer": "A", "album": "", "poster_url": "", "app_id": "", "paused_by_pippo": False},
            {"status": "playing", "song": "New Song", "singer": "B", "album": "", "poster_url": "", "app_id": "", "paused_by_pippo": False},
            {"status": "playing", "song": "New Song", "singer": "B", "album": "", "poster_url": "", "app_id": "", "paused_by_pippo": False},
        ]
        with patch.object(ctrl, "get_now_playing", side_effect=snaps), patch(
            "spotify_assistant._run_winrt_smtc_command",
            side_effect=[(True, "resumed"), (True, "next")],
        ), patch("spotify_assistant._send_media_vk") as mock_vk, patch(
            "spotify_assistant.time.sleep"
        ):
            res = ctrl.control_playback("skip")

        self.assertEqual(res["action"], "next")
        self.assertEqual(res["now_playing"]["song"], "New Song")
        mock_vk.assert_called_once_with(spotify_assistant._VK_MEDIA_NEXT_TRACK)

    def test_voice_upload_endpoint_transcribes_and_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "voice_ep.db"
            mock_spotify = MagicMock(spec=spotify_assistant.SpotifyDesktopController)
            mock_spotify.pause_if_playing.return_value = False
            mock_spotify.resume_if_paused.return_value = False
            mock_spotify.get_now_playing.return_value = {
                "status": "closed",
                "song": "",
                "singer": "",
                "album": "",
                "poster_url": "",
                "app_id": "",
                "paused_by_pippo": False,
            }
            with patch("bridge.load_api_keys", return_value=("gsk_t", "gem_t")), patch(
                "bridge.Groq"
            ) as mock_groq_cls, patch("bridge.GeminiResponder") as mock_gem_cls:
                mock_groq_cls.return_value.audio.transcriptions.create.return_value = "Skip this track"
                mock_gem = mock_gem_cls.return_value
                mock_gem.last_model_used = "gemini-3.5-flash-lite"
                mock_gem.ask.return_value = "Skipping now, Master."
                ctrl = bridge.VoiceAssistantController(
                    db_path=db_path,
                    hydrate_memory=False,
                    spotify_controller=mock_spotify,
                )
            app = server.create_app(db_path=db_path, controller=ctrl, start_bridge=False)
            with TestClient(app) as client:
                r = client.post(
                    "/api/voice?speak=false",
                    content=b"fake-audio-bytes",
                    headers={"X-Audio-Filename": "desktop.webm"},
                )
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["turn"]["user_text"], "Skip this track")
                self.assertEqual(r.json()["turn"]["ai_reply"], "Skipping now, Master.")


if __name__ == "__main__":
    unittest.main()
