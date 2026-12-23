"""Reproduce a blocked bank without live keyboard input or recorded images."""

import unittest

import numpy as np

from bot.minimap import map_displacement, map_translation
from bot.river import RiverEscape
from bot.terrain import WaterEstimate


class RiverEscapeTests(unittest.TestCase):
    water = WaterEstimate(True, .8, .9, .8, .65, surrounded=True)
    dry = WaterEstimate(False, .1, .1, .1, .04)

    def setUp(self):
        self.texture = np.random.default_rng(42).integers(5, 58, (161, 161), dtype=np.uint8)
        self.escape = RiverEscape()

    def plan(self, inland=0, shift=0, water=None):
        terrain = np.roll(self.texture, shift, axis=1)
        return self.escape.plan(water or self.water, inland, terrain, None, False)

    def test_arrow_turn_is_not_travel(self):
        turned = self.texture.copy()
        turned[66:95, 66:95] = 60
        self.assertEqual(map_displacement(self.texture, turned), 0)
        self.assertEqual(map_displacement(self.texture, np.roll(turned, 3, axis=0)), 3)
        self.assertEqual(map_translation(self.texture, np.roll(turned, 3, axis=0)), (0, 3))
        self.assertIsNone(map_displacement(self.texture, np.zeros_like(turned)))
        self.assertIsNone(map_displacement(None, turned))

    def test_turn_then_walk_even_with_water_in_front(self):
        self.assertEqual(self.plan(-85).key, "A")
        self.assertEqual(self.plan(-12).key, "W")
        self.assertEqual(self.plan(10, shift=3).key, "W")
        self.assertEqual(self.escape.distance, 3)

    def test_two_blocked_steps_trigger_a_detour_then_return_inland(self):
        self.assertEqual(self.plan().key, "W")
        self.assertEqual(self.plan().key, "W")
        self.assertEqual(self.plan().name, "river_detour")
        self.assertEqual(self.plan(-50).key, "W")
        self.assertEqual(self.plan(-50, 2).key, "W")
        self.assertEqual(self.plan(-50, 4).key, "W")
        self.assertEqual(self.plan(-50, 6).key, "A")
        self.assertEqual(self.escape.detour, 0)

    def test_need_sustained_dry_ground_to_exit(self):
        self.plan()
        self.plan(None, 2, self.dry)
        self.plan(None, 4, self.dry)
        self.assertTrue(self.escape.active)
        self.plan(0, 6)
        self.assertEqual(self.escape.dry_frames, 0)
        self.plan(None, 8, self.dry)
        self.plan(None, 10, self.dry)
        self.assertIsNone(self.plan(None, 12, self.dry))
        self.assertFalse(self.escape.active)

    def test_no_movement_does_not_count_as_exit(self):
        self.plan()
        for _ in range(5):
            self.plan(None, 0, self.dry)
        self.assertTrue(self.escape.active)
        self.assertFalse(self.escape.made_progress)

    def test_missing_bearing_does_not_cause_endless_turns(self):
        actions = [self.plan(None).key for _ in range(4)]
        self.assertEqual(actions[-1], "W")

    def test_dry_ground_with_river_on_map_exits_after_progress(self):
        self.assertEqual(self.plan().key, "W")
        self.plan(60, 2, self.dry)
        self.plan(60, 2, self.dry)
        self.assertIsNone(self.plan(60, 2, self.dry))
        self.assertFalse(self.escape.active)

    def test_oscillating_bank_bearing_probes_visible_dry_ground(self):
        self.escape.detour = 4
        first = self.plan(28, water=self.dry)
        second = self.plan(130, water=self.dry)
        third = self.plan(28, water=self.dry)
        self.assertEqual((first.key, second.key), ("A", "D"))
        self.assertLess(first.seconds, .25)
        self.assertLess(second.seconds, .25)
        self.assertEqual((third.key, third.name), ("W", "shore_probe"))

    def test_uncertain_ground_retreats_instead_of_probing_forward(self):
        self.escape.detour = 4
        uncertain = WaterEstimate(False, .2, .1, .2, .7)
        actions = [self.plan(angle, water=uncertain)
                   for angle in (28, 130, 28)]
        self.assertEqual([action.key for action in actions], ["A", "D", "S"])
        self.assertEqual(actions[-1].name, "shore_retrace")

    def test_dry_grass_exits_even_when_gray_rocks_and_river_marker_remain(self):
        self.assertEqual(self.plan().key, "W")
        rocky_grass = WaterEstimate(False, .2, .4, .2, .35)
        self.plan(80, 2, rocky_grass)
        self.plan(80, 4, rocky_grass)
        self.assertTrue(self.escape.active)
        self.assertIsNone(self.plan(80, 6, rocky_grass))
        self.assertFalse(self.escape.active)

    def test_repeated_alignment_moves_instead_of_rotating_forever(self):
        actions = [self.plan(angle, water=self.dry) for angle in (-50, 130, -50)]
        self.assertEqual([action.key for action in actions], ["A", "D", "W"])
        self.assertEqual(actions[-1].name, "shore_probe")
