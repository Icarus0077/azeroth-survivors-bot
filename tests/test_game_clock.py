"""A corrupted HUD timer must not lock the bot into premature boss search."""

import unittest

from bot.bosses import BossRoute
from bot.game_clock import GameClock


class GameClockTests(unittest.TestCase):
    def test_recorded_feralas_timer_glitch_does_not_start_boss_search(self):
        clock = GameClock()
        route = BossRoute(zone="Feralas")
        self.assertTrue(clock.update("00:00", 0))
        self.assertTrue(clock.update("00:12", 12))
        self.assertFalse(clock.update("60:00", 13))
        route.update(lines=(), seconds=clock.seconds, bar_visible=False, bar_name=None)
        self.assertFalse(route.due)
        self.assertEqual(clock.seconds, 12)
        self.assertTrue(clock.update("00:13", 14))
        self.assertTrue(clock.update("04:00", 240))
        route.update(lines=(), seconds=clock.seconds, bar_visible=False, bar_name=None)
        self.assertTrue(route.due)

    def test_bad_seconds_and_large_but_valid_jump_are_ignored(self):
        clock = GameClock()
        clock.update("01:10", 70)  # attaching to an ongoing run needs confirmation
        self.assertTrue(clock.update("01:11", 71))
        self.assertFalse(clock.update("01:90", 72))
        self.assertFalse(clock.update("20:00", 73))
        self.assertFalse(clock.update("00:30", 74))
        self.assertEqual(clock.seconds, 71)
        self.assertTrue(clock.update("01:14", 75))

    def test_attach_midrun_requires_two_consistent_readings(self):
        clock = GameClock()
        self.assertFalse(clock.update("30:00", 0))
        self.assertFalse(clock.update("08:00", 1))
        self.assertTrue(clock.update("08:02", 3))
        self.assertEqual(clock.seconds, 482)


if __name__ == "__main__":
    unittest.main()
