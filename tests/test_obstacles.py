"""A blocked route gives way to terrain safety and later cache collection."""

import unittest
from unittest.mock import Mock, patch

from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.obstacles import (Avoidance, BlockedApproach, NavigationMemory,
                           ObstacleTracker, WaterStallTracker)
from bot.terrain import WaterEstimate


class ObstacleTrackerTests(unittest.TestCase):
    def test_one_stationary_forward_step_signals_a_block(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(None, True, True))
        self.assertTrue(tracker.update(0, True, True))
        self.assertFalse(tracker.update(2, True, True))

    def test_progress_or_unsafe_ground_clears_the_counter(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(.4, True, True))
        self.assertFalse(tracker.update(0, True, False))
        self.assertFalse(tracker.update(.4, True, True))
        self.assertFalse(tracker.update(2, True, True))
        self.assertFalse(tracker.update(.4, False, True))
        self.assertFalse(tracker.update(.4, True, True))

    def test_brief_turns_between_blocked_forward_steps_still_trigger(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(.4, True, True))
        self.assertFalse(tracker.update(.4, False, True))
        self.assertTrue(tracker.update(.4, True, True))

    def test_many_turn_only_frames_expire_an_old_stall(self):
        tracker = ObstacleTracker()
        self.assertFalse(tracker.update(.4, True, True))
        for _ in range(4):
            self.assertFalse(tracker.update(.4, False, True))
        self.assertFalse(tracker.update(.4, True, True))

    def test_detour_rechecks_after_one_blocked_step(self):
        tracker = ObstacleTracker()
        self.assertTrue(tracker.update(0, True, True, recovering=True))
        self.assertFalse(tracker.update(2, True, True, recovering=True))


class NavigationMemoryTests(unittest.TestCase):
    def test_remembers_blocked_heading_only_near_the_collision(self):
        memory = NavigationMemory()
        memory.remember((0, -1), "D", 10)
        # A fresh collision must not trigger the same detour again while the
        # player is still beside it. Re-arm only after leaving the area.
        self.assertIsNone(memory.turn_away((0, -1), 11))
        self.assertIsNone(memory.turn_away((0, 1), 11))
        memory.observe((0, 5))
        self.assertIsNone(memory.turn_away((0, -1), 12))
        memory.observe((0, 31))
        self.assertIsNone(memory.turn_away((0, -1), 13))
        memory.observe((0, -28))
        self.assertEqual(memory.turn_away((0, -1), 14), "D")
        self.assertIsNone(memory.turn_away((0, 1), 14))

    def test_edge_memory_lasts_longer_and_lost_position_discards_it(self):
        memory = NavigationMemory()
        memory.remember((1, 0), "A", 10, boundary=True)
        memory.observe((50, 0))
        memory.observe((-43, 0))
        self.assertIsNotNone(memory.avoid((1, 0), 60))
        self.assertIsNone(memory.turn_away((1, 0), 60))
        memory.observe(None)
        self.assertIsNone(memory.avoid((1, 0), 60))
        memory.observe(None)
        self.assertIsNone(memory.avoid((1, 0), 61))
        memory.remember((1, 0), "A", 62, boundary=True)
        self.assertIsNone(memory.avoid((1, 0), 63))

    def test_remembered_edge_turns_inland_before_reaching_it_again(self):
        memory = NavigationMemory()
        memory.remember((1, 0), "A", 10, boundary=True)
        memory.observe((45, 0))
        memory.observe((-29, 0))
        avoidance = memory.avoid((1, 0), 20)
        self.assertIsNotNone(avoidance)
        self.assertTrue(avoidance.boundary)
        self.assertEqual(avoidance.heading, (-1, 0))
        self.assertIsNone(memory.avoid((-1, 0), 20))

    def test_known_edge_covers_a_lateral_stretch_of_the_same_border(self):
        memory = NavigationMemory()
        memory.remember((1, 0), "A", 10, boundary=True)
        memory.observe((10, -60))
        self.assertEqual(memory.avoid((1, 0), 20).heading, (-1, 0))
        self.assertIsNone(memory.avoid((0, 1), 20))

    def test_remembered_hill_avoids_a_new_approach_direction(self):
        memory = NavigationMemory()
        memory.remember((0, -1), "D", 10)
        memory.observe((-12, 0))
        avoidance = memory.avoid((-1, 0), 20)
        self.assertIsNotNone(avoidance)
        self.assertFalse(avoidance.boundary)
        self.assertEqual(avoidance.heading, (1, 0))
        self.assertIsNone(memory.avoid((1, 0), 20))
        memory.observe(None)
        self.assertIsNone(memory.avoid((-1, 0), 21))

    def test_one_unreadable_map_frame_still_records_an_edge(self):
        memory = NavigationMemory()
        memory.observe(None)
        memory.remember((1, 0), "A", 10, boundary=True)
        memory.observe((0, 0))
        self.assertEqual(memory.avoid((1, 0), 11).heading, (-1, 0))

    def test_hill_beside_edge_steers_away_from_both(self):
        memory = NavigationMemory()
        memory.blocked = [BlockedApproach(10, 0, (1, 0), "A", 36, 100, boundary=True),
                          BlockedApproach(0, 10, (0, 1), "D", 20, 100)]
        avoidance = memory.avoid((.7, .7), 20)
        self.assertIsNotNone(avoidance)
        self.assertTrue(avoidance.boundary)
        self.assertLess(avoidance.heading[0], -.5)
        self.assertLess(avoidance.heading[1], -.3)

    def test_known_edge_remains_blocked_later_in_the_same_run(self):
        memory = NavigationMemory()
        memory.remember((1, 0), "A", 10, boundary=True)
        self.assertIsNotNone(memory.avoid((1, 0), 610))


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

    def test_tree_detour_realigns_and_resumes_a_cache(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.movement._wait.assert_called_with(self.keyboard, .8)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.movement._wait.assert_called_with(self.keyboard, .55)
            for _ in range(6):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                                 "obstacle_detour")
                self.keyboard.hold.assert_called_with(VK["W"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "obstacle_realign")
            self.keyboard.hold.assert_called_with(VK["A"])
            for _ in range(2):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                                 "obstacle_probe")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "move")
            self.movement.avoid_cache_until = float("-inf")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "cache_seek")

    def test_rock_face_lengthens_flank_on_the_same_side(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            for _ in range(4):
                self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["D"])
            self.assertEqual(self.movement.obstacle_steps, 8)

    def test_failed_first_flank_step_immediately_replans(self):
        tracker = ObstacleTracker()
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_detour")
            stalled = tracker.update(0, self.movement.walked_forward, True,
                                     recovering=self.movement.obstacle_phase == 3)
            self.assertTrue(stalled)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                obstacle_stall=stalled), "obstacle_backtrack")
            self.assertEqual(self.movement.obstacle_steps, 8)

    def test_blocked_forward_probe_starts_a_longer_flank(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            for _ in range(6):
                self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_realign")
            for _ in range(2):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                                 "obstacle_probe")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.assertEqual(self.movement.obstacle_steps, 8)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["D"])

    def test_repeated_rock_block_reverses_the_detour_side(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, obstacle_stall=True)
            self.movement.step(self.keyboard, False, self.dry, None)
            for attempt in range(3):
                for _ in range(self.movement.obstacle_steps):
                    self.movement.step(self.keyboard, False, self.dry, None)
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                    obstacle_stall=True), "obstacle_backtrack")
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                                 "obstacle_turn")
                self.keyboard.hold.assert_called_with(VK["A" if attempt >= 1 else "D"])
                self.assertEqual(self.movement.obstacle_steps, 8 if attempt != 1 else 6)

    def test_avoids_known_edge_without_waiting_for_another_warning(self):
        with patch.object(self.movement, "_wait", return_value=None):
            edge = Avoidance((-1, 0), True, "D")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True, heading=(1, 0),
                                                avoidance=edge), "memory_avoid_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True, heading=(0, 1)),
                             "memory_avoid_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True, heading=(-1, 0)),
                             "memory_avoid_inland")
            for _ in range(8):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                    boss_due=True), "memory_avoid_leave_corner")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                boss_due=True), "memory_avoid_safety")

    def test_avoids_known_hill_before_chasing_a_cache(self):
        with patch.object(self.movement, "_wait", return_value=None):
            hill = Avoidance((0, 1), False, "A")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                heading=(0, -1), avoidance=hill),
                             "memory_avoid_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                heading=(0, 1)), "memory_avoid_inland")
            for _ in range(5):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                                 "memory_avoid_leave_corner")

    def test_new_edge_warning_interrupts_a_remembered_route(self):
        with patch.object(self.movement, "_wait", return_value=None):
            edge = Avoidance((-1, 0), True, "D")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                heading=(1, 0), avoidance=edge),
                             "memory_avoid_turn")
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                heading=(1, 0)), "boundary_backtrack")
            self.assertIsNone(self.movement.memory_avoidance)

    def test_first_detour_uses_cache_side(self):
        left_cache = CacheBearing(30, 20, -20)
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, left_cache,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, left_cache),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_remembered_wall_starts_detour_before_another_collision(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                blocked_turn="A"), "obstacle_backtrack")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_remembered_wall_prevents_forward_step_after_probe(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.obstacle_phase = 5
            self.movement.obstacle_steps = 0
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                blocked_turn="A"), "obstacle_backtrack")
            self.keyboard.hold.assert_called_with(VK["S"])

    def test_wall_during_boundary_escape_switches_to_obstacle_detour(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, True, self.dry, None)
            for _ in range(4):
                self.movement.step(self.keyboard, False, self.dry, None)
            self.assertEqual(self.movement.boundary_phase, 4)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                obstacle_stall=True), "obstacle_backtrack")
            self.assertEqual(self.movement.boundary_phase, 0)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                             "obstacle_turn")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_water_overrides_a_remembered_wall(self):
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, water, self.cache,
                                                blocked_turn="A"), "water_avoidance")
            self.assertEqual(self.movement.obstacle_phase, 0)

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
