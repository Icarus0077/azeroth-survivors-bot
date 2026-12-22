"""A blocked route gives way to terrain safety and later cache collection."""

import unittest
from unittest.mock import Mock, patch

from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.obstacles import ObstacleTracker, WaterStallTracker
from bot.terrain import WaterEstimate


class ObstacleTrackerTests(unittest.TestCase):
    def test_only_three_stationary_forward_steps_signal_a_block(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(None, True, True))
        self.assertFalse(tracker.update(0, True, True))
        self.assertFalse(tracker.update(0, True, True))
        self.assertTrue(tracker.update(0, True, True))
        self.assertFalse(tracker.update(0, True, True))

    def test_progress_or_unsafe_ground_clears_the_counter(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(0, True, True))
        self.assertFalse(tracker.update(0, True, False))
        self.assertFalse(tracker.update(0, True, True))
        self.assertFalse(tracker.update(2, True, True))
        self.assertFalse(tracker.update(0, False, True))
        self.assertFalse(tracker.update(0, True, True))

    def test_brief_turns_between_blocked_forward_steps_still_trigger(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(0, True, True))
        self.assertFalse(tracker.update(0, False, True))
        self.assertFalse(tracker.update(0, True, True))
        self.assertFalse(tracker.update(0, False, True))
        self.assertTrue(tracker.update(0, True, True))

    def test_many_turn_only_frames_expire_an_old_stall(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(0, True, True))
        for _ in range(4):
            self.assertFalse(tracker.update(0, False, True))
        self.assertFalse(tracker.update(0, True, True))

    def test_detour_rechecks_after_two_blocked_steps(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(0, True, True, recovering=True))
        self.assertTrue(tracker.update(0, True, True, recovering=True))


class WaterStallTrackerTests(unittest.TestCase):
    def test_repeated_turns_at_the_same_bank_trigger_retreat(self):
        tracker = WaterStallTracker()
        self.assertFalse(tracker.update(0, "bank_turn", True))
        self.assertFalse(tracker.update(0, "water_avoidance", True))
        self.assertTrue(tracker.update(0, "bank_turn", True))
        self.assertFalse(tracker.update(0, "bank_retrace", True))

    def test_actual_movement_and_dry_ground_reset_bank_stall(self):
        tracker = WaterStallTracker()
        self.assertFalse(tracker.update(0, "bank_turn", True))
        self.assertFalse(tracker.update(1.4, "bank_turn", True))
        self.assertFalse(tracker.update(0, "bank_turn", True))
        self.assertFalse(tracker.update(0, "bank_turn", False))
        self.assertFalse(tracker.update(0, "bank_turn", True))


class RecoveryMovementTests(unittest.TestCase):
    def setUp(self):
        self.movement = Movement(42)
        self.keyboard = Mock()
        self.dry = WaterEstimate(False, 0, 0, 0, 0)
        self.cache = CacheBearing(30, 30, 0)

    def test_blocked_fence_detours_then_resumes_a_cache(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.movement._wait.assert_called_with(self.keyboard, .7)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.movement._wait.assert_called_with(self.keyboard, .6)
            for _ in range(5):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                                 "obstacle_detour")
                self.keyboard.hold.assert_called_with(VK["W"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "move")
            self.movement.avoid_cache_until = float("-inf")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "cache_seek")

    def test_blocked_again_during_detour_continues_around_same_side(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            for _ in range(6):
                self.movement.step(self.keyboard, False, self.dry, None)
            self.movement.step(self.keyboard, False, self.dry, None,
                               obstacle_stall=True)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_repeated_fence_block_reverses_the_detour_side(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            for attempt in range(3):
                self.movement.step(self.keyboard, False, self.dry, None)
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                    obstacle_stall=True), "obstacle_backtrack")
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                                 "obstacle_turn")
                self.keyboard.hold.assert_called_with(VK["A" if attempt == 2 else "D"])

    def test_water_interrupts_fence_detour_and_keeps_cache_waiting(self):
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, self.cache,
                               obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, self.cache)
            self.assertEqual(self.movement.step(self.keyboard, False, water, self.cache),
                             "water_avoidance")
            self.assertEqual(self.movement.obstacle_phase, 0)
            self.assertGreater(self.movement.avoid_cache_until, 0)

    def test_stalled_bank_retreats_from_water_before_chasing_cache(self):
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, water, self.cache,
                                                water_stall=True), "bank_retrace")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.assertEqual(self.movement.step(self.keyboard, False, water, self.cache),
                             "water_avoidance")

    def test_map_only_bank_warning_also_backtracks(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                inland=-60, water_stall=True),
                             "bank_retrace")
            self.keyboard.hold.assert_called_with(VK["S"])


if __name__ == "__main__":
    unittest.main()
