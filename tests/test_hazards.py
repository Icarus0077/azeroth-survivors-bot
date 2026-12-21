"""Avoid broad orange ground effects while ignoring armor and thin totem beams."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from bot.buildings import BuildingEstimate
from bot.hazards import OrangeHazard, detect_orange_hazard
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.terrain import WaterEstimate


class OrangeVisionTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (864, 686), (80, 95, 35))
        self.orange = (255, 110, 15)

    def rectangle(self, bounds):
        w, h = self.image.size
        ImageDraw.Draw(self.image).rectangle(
            (round(bounds[0] * w), round(bounds[2] * h),
             round(bounds[1] * w), round(bounds[3] * h)), fill=self.orange)

    def test_large_orange_ground_area_steers_to_clear_side(self):
        self.rectangle((.60, .80, .42, .82))
        hazard = detect_orange_hazard(self.image)
        self.assertTrue(hazard.risk)
        self.assertEqual(hazard.safer_turn(), "A")
        self.image = Image.new("RGB", (864, 686), (80, 95, 35))
        self.rectangle((.20, .40, .42, .82))
        self.assertEqual(detect_orange_hazard(self.image).safer_turn(), "D")

    def test_orange_underfoot_is_dangerous(self):
        self.rectangle((.43, .57, .65, .82))
        self.assertTrue(detect_orange_hazard(self.image).risk)

    def test_character_armor_and_thin_beam_are_not_ground_hazards(self):
        self.rectangle((.40, .60, .42, .62))
        self.assertFalse(detect_orange_hazard(self.image).risk)
        self.image = Image.new("RGB", (864, 686), (80, 95, 35))
        ImageDraw.Draw(self.image).line((580, 280, 720, 550), fill=self.orange, width=3)
        self.assertFalse(detect_orange_hazard(self.image).risk)

    def test_partial_warning_circle_near_feet_is_detected(self):
        self.rectangle((.47, .55, .70, .80))
        self.rectangle((.60, .70, .69, .81))
        self.assertTrue(detect_orange_hazard(self.image).risk)


class OrangeMovementTests(unittest.TestCase):
    def setUp(self):
        self.movement = Movement(42)
        self.keyboard = Mock()
        self.dry = WaterEstimate(False, 0, 0, 0, 0)
        self.cache = CacheBearing(30, 30, 0)
        self.right_hazard = OrangeHazard(True, 0, 0, 0, .8, .7)

    def test_turn_then_move_away_before_resuming_cache_or_elite(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, orange=self.right_hazard), "orange_turn")
            self.keyboard.hold.assert_called_with(VK["A"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True), "orange_escape")
            self.keyboard.hold.assert_called_with(VK["W"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache), "cache_seek")

    def test_retrace_only_first_step_into_orange(self):
        underfoot = OrangeHazard(True, 0, 0, .6, .8, .7)
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, self.cache)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_retrace")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_escape")

    def test_expired_escape_does_not_move_blindly_after_pause(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None, orange=self.right_hazard)
            self.movement.orange_phase_at -= 5
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache), "cache_seek")

    def test_building_and_water_take_priority(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                BuildingEstimate(turn_away="D"),
                                                orange=self.right_hazard), "building_avoidance")
        movement = Movement(42)
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(self.keyboard, False, water, None,
                                           orange=self.right_hazard), "water_avoidance")

    def test_critical_health_retreats_before_focusing_foe_or_cache(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.02), "critical_retreat_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.02), "critical_retreat_move")
            self.assertTrue(self.movement.retreating)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.7), "foe_orbit")
            self.assertFalse(self.movement.retreating)
