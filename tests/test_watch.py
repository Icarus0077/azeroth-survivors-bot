"""Verify that the listener starts one run only after the user enters a zone."""

import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call, patch

from bot.watch import EntryGate, _run_watcher, play_one_run, wait_for_entry


class EntryGateTests(unittest.TestCase):
    def test_enter_requires_two_consecutive_ready_frames(self):
        gate = EntryGate()
        self.assertFalse(gate.observe("main_menu"))
        self.assertFalse(gate.observe("ready"))
        self.assertFalse(gate.observe("playing"))
        self.assertFalse(gate.observe("ready"))
        self.assertTrue(gate.observe("ready"))

    def test_second_run_requires_a_result_or_menu_first(self):
        gate = EntryGate(require_idle_screen=True)
        self.assertFalse(gate.observe("ready"))
        self.assertFalse(gate.observe("ready"))
        self.assertFalse(gate.observe("playing"))
        self.assertFalse(gate.observe("level_up"))
        self.assertFalse(gate.observe("ready"))
        self.assertFalse(gate.observe("main_menu"))
        self.assertFalse(gate.observe("ready"))
        self.assertTrue(gate.observe("ready"))

    def test_focus_loss_resets_ready_confirmation(self):
        gate = EntryGate()
        self.assertFalse(gate.observe("ready"))
        gate.reset()
        self.assertFalse(gate.observe("ready"))
        self.assertTrue(gate.observe("ready"))

    def test_existing_run_requires_two_confirmed_frames(self):
        gate = EntryGate()
        self.assertFalse(gate.observe("playing"))
        self.assertFalse(gate.observe("playing", active_run=True))
        self.assertTrue(gate.observe("playing", active_run=True))
        blocked = EntryGate(require_idle_screen=True)
        self.assertFalse(blocked.observe("level_up", active_run=True))
        self.assertFalse(blocked.observe("main_menu"))
        self.assertFalse(blocked.observe("level_up", active_run=True))
        self.assertTrue(blocked.observe("level_up", active_run=True))


class WatcherTests(unittest.TestCase):
    def test_waits_for_foreground_and_enter_without_sending_input(self):
        vision = Mock()
        vision.observe.side_effect = [SimpleNamespace(state=state)
                                      for state in ("main_menu", "ready", "ready")]
        with patch("bot.watch.mss.MSS"), patch("bot.watch.find_game_window", return_value=42), \
                patch("bot.watch.game_is_foreground", side_effect=[False, True, True, True]), \
                patch("bot.watch.capture_client", return_value=object()) as capture, \
                patch("bot.watch._stop_requested", return_value=False), \
                patch("bot.watch.time.sleep"):
            self.assertEqual(wait_for_entry(vision), 42)
        self.assertEqual(capture.call_count, 3)
        self.assertEqual(vision.observe.call_count, 3)

    def test_stops_waiting_with_f8(self):
        with patch("bot.watch.mss.MSS"), patch("bot.watch._stop_requested",
                                              side_effect=[False, True]), \
                patch("bot.watch.find_game_window", side_effect=RuntimeError("No game")), \
                patch("bot.watch.time.sleep"):
            self.assertIsNone(wait_for_entry(Mock()))

    def test_attaches_after_enter_was_missed(self):
        vision = Mock()
        vision.observe.side_effect = [SimpleNamespace(state="level_up", cards=(1, 2, 3)),
                                      SimpleNamespace(state="level_up", cards=(1, 2, 3))]
        with patch("bot.watch.mss.MSS"), patch("bot.watch.find_game_window", return_value=42), \
                patch("bot.watch.game_is_foreground", return_value=True), \
                patch("bot.watch.capture_client", return_value=object()), \
                patch("bot.watch._stop_requested", return_value=False), \
                patch("bot.watch.time.sleep"):
            self.assertEqual(wait_for_entry(vision), 42)
        self.assertEqual(vision.observe.call_count, 2)

    def test_playing_requires_visible_timer_and_health(self):
        vision = Mock()
        vision.observe.side_effect = [SimpleNamespace(state="playing", timer="00:10", health=None),
                                      SimpleNamespace(state="playing", timer="00:11", health=.8),
                                      SimpleNamespace(state="playing", timer="00:12", health=.8)]
        with patch("bot.watch.mss.MSS"), patch("bot.watch.find_game_window", return_value=42), \
                patch("bot.watch.game_is_foreground", return_value=True), \
                patch("bot.watch.capture_client", return_value=object()), \
                patch("bot.watch._stop_requested", return_value=False), \
                patch("bot.watch.time.sleep"):
            self.assertEqual(wait_for_entry(vision), 42)
        self.assertEqual(vision.observe.call_count, 3)

    def test_starts_each_user_enter_and_stops_on_f8(self):
        with patch("bot.watch.enable_dpi_awareness"), patch("bot.watch.Vision"), \
                patch("bot.watch.wait_for_entry", side_effect=[42, 42]) as wait, \
                patch("bot.watch.play_one_run",
                      side_effect=[(0, "defeat"), (0, "stopped_f8")]) as play, \
                patch("bot.watch._stop_requested", return_value=False):
            with redirect_stdout(StringIO()):
                _run_watcher(60)
        self.assertEqual(wait.call_args_list,
                         [call(ANY, require_idle_screen=False),
                          call(ANY, require_idle_screen=False)])
        self.assertEqual(play.call_args_list, [call(60), call(60)])

    def test_timeout_requires_a_fresh_menu(self):
        with patch("bot.watch.enable_dpi_awareness"), patch("bot.watch.Vision"), \
                patch("bot.watch.wait_for_entry", side_effect=[42, None]) as wait, \
                patch("bot.watch.play_one_run", return_value=(0, "timeout")), \
                patch("bot.watch._stop_requested", return_value=False):
            with redirect_stdout(StringIO()):
                _run_watcher(60)
        self.assertEqual(wait.call_args_list[-1].kwargs,
                         {"require_idle_screen": True})

    def test_child_result_is_forwarded_and_recognized(self):
        process = Mock()
        process.stdout = iter(('model ready\n',
                               '{"kind": "end", "outcome": "defeat"}\n'))
        process.wait.return_value = 0
        with patch("bot.watch.subprocess.Popen") as popen:
            popen.return_value.__enter__.return_value = process
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(play_one_run(120), (0, "defeat"))
        self.assertIn("model ready", output.getvalue())
        self.assertEqual(popen.call_args.args[0][-2:], ["--max-seconds", "120"])

    def test_redirected_windows_log_survives_unicode_after_defeat(self):
        process = Mock()
        process.stdout = iter(('{"kind":"end","outcome":"defeat"}\n',
                               '{"kind":"memory_report","enemy":"Thornhoof · \ufffd"}\n'))
        process.wait.return_value = 0
        with patch("bot.watch.subprocess.Popen") as popen, \
                TextIOWrapper(BytesIO(), encoding="cp1252") as log, redirect_stdout(log):
            popen.return_value.__enter__.return_value = process
            self.assertEqual(play_one_run(120), (0, "defeat"))
            self.assertEqual(popen.call_args.kwargs["env"]["PYTHONIOENCODING"], "utf-8")
            self.assertIn(b"memory_report", log.buffer.getvalue())
