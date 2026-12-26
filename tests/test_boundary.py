"""Recover from a zone edge without repeatedly reacting to old chat lines."""

import unittest
from unittest.mock import Mock, patch

from bot.boundary import BoundaryTracker, boundary_warning_count
from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.obstacles import ObstacleTracker
from bot.terrain import WaterEstimate
from bot.vision import TextLine


def warning(text: str = "You cannot leave the battlefield.") -> TextLine:
    return TextLine(text, .102, .86, 1)


class BoundaryTrackerTests(unittest.TestCase):
    def test_one_warning_is_enough_and_ocr_typo_still_counts(self):
        self.assertEqual(boundary_warning_count((warning(),)), 1)
        self.assertEqual(boundary_warning_count((warning("You carnot leave the battlefield."),)), 1)
        self.assertEqual(boundary_warning_count((warning("u cannat leave the bat"),)), 1)
        self.assertEqual(boundary_warning_count((TextLine("Zevrim enters the battlefield!", .1, .8, 1),)), 0)
        self.assertEqual(boundary_warning_count((warning("Zevrim leaves the battlefield."),)), 0)

    def test_stale_chat_needs_new_warning_even_if_other_scenery_blocks_movement(self):
        tracker = BoundaryTracker()
        lines = (warning(),)
        self.assertTrue(tracker.update(lines, None, False))
        self.assertFalse(tracker.update(lines, 2, True))
        self.assertFalse(tracker.update(lines, 0, True))
        self.assertFalse(tracker.update(lines, 0, True))
        self.assertFalse(tracker.update(lines, 0, True))
        self.assertFalse(tracker.update((), 0, True))
        self.assertFalse(tracker.update((), 0, True))
        self.assertFalse(tracker.update((), 0, True))
        self.assertFalse(tracker.update(lines, 2, True))
        for _ in range(12):
            self.assertFalse(tracker.update((), 0, True))
        self.assertTrue(tracker.update(lines, 2, True))

    def test_ocr_count_fluctuation_does_not_replay_old_warning(self):
        tracker = BoundaryTracker()
        first = warning()
        second = TextLine(first.text, .102, .84, 1)
        self.assertTrue(tracker.update((first, second), None, False))
        self.assertFalse(tracker.update((first,), 2, True))
        self.assertFalse(tracker.update((first, second), 2, True))

    def test_wall_during_edge_escape_is_not_another_edge_warning(self):
        tracker = BoundaryTracker()
        self.assertFalse(tracker.update((), 0, True, escaping=True))
        self.assertFalse(tracker.update((), 2, True, escaping=True))

    def test_old_edge_chat_does_not_hide_a_tree_collision(self):
        boundary = BoundaryTracker()
        obstacle = ObstacleTracker()
        lines = (warning(),)
        self.assertTrue(boundary.update(lines, None, False))
        self.assertFalse(boundary.update(lines, 0, True))
        self.assertTrue(obstacle.update(0, True, safe_ground=True))


class BoundaryMovementTests(unittest.TestCase):
    def setUp(self):
        self.movement = Movement(42)
        self.keyboard = Mock()
        self.dry = WaterEstimate(False, 0, 0, 0, 0)
        self.cache = CacheBearing(30, 30, 0)

    def reach_inland(self, *, boss_due: bool = False, blocked_turn: str | None = None):
        for _ in range(5):
            action = self.movement.step(self.keyboard, False, self.dry, self.cache,
                                        boss_due=boss_due, blocked_turn=blocked_turn)
            if action == "boundary_inland":
                return
            self.assertEqual(action, "boundary_turn")
        self.fail("No inland movement after the fallback turns")

    def test_reverses_turns_and_walks_inland_before_cache_or_boss(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, self.cache,
                                                boss_due=True), "boundary_backtrack")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True), "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.reach_inland(boss_due=True)
            self.keyboard.hold.assert_called_with(VK["W"])
            for _ in range(12):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                    boss_due=True), "boundary_leave_corner")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True), "boundary_safety")
            self.movement.boundary_safety_until = float("-inf")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True), "boss_search")
            self.assertEqual(self.movement.boundary_attempts, 1)

    def test_new_warning_during_escape_replans_the_inland_turn(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            self.reach_inland()
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None),
                             "boundary_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["A"])
            self.assertEqual(self.movement.boundary_attempts, 2)

    def test_later_separate_edge_recovery_tries_other_direction(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            self.reach_inland()
            for _ in range(13):
                self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None),
                             "boundary_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_remembered_edge_keeps_a_safe_turn_on_return(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                blocked_turn="A"), "boundary_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                blocked_turn="A"), "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_boss_warning_interrupts_corner_escape(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            self.reach_inland()
            hazard = OrangeHazard(True, underfoot=.5, ring=True)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=hazard), "orange_retrace")
            self.assertEqual(self.movement.boundary_phase, 4)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "boundary_leave_corner")

    def test_remembered_edge_does_not_interrupt_escape_but_blocks_return(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                blocked_turn="A"), "boundary_turn")
            self.reach_inland(blocked_turn="A")
            for _ in range(12):
                self.movement.step(self.keyboard, False, self.dry, None,
                                   blocked_turn="A")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                blocked_turn="A"), "obstacle_backtrack")
            self.keyboard.hold.assert_called_with(VK["S"])

    def test_heading_guides_several_turns_until_facing_inland(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                heading=(0, 1)), "boundary_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(0, 1)), "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(-1, 0)), "boundary_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(0, -1)), "boundary_inland")

    def test_arrow_reappearing_mid_fallback_does_not_reverse_new_heading(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "boundary_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(1, 0)), "boundary_turn")
            self.assertIsNone(self.movement.boundary_target)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(0, 1)), "boundary_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(0, 1)), "boundary_inland")

    def test_water_still_takes_priority_over_boundary(self):
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, water, None),
                             "water_avoidance")
            self.assertEqual(self.movement.boundary_phase, 0)
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                inland=-66), "bank_turn")
            self.assertEqual(self.movement.boundary_phase, 0)


if __name__ == "__main__":
    unittest.main()
