"""Screen and input tests without recording game assets or sending real keys."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from bot.buildings import BuildingEstimate, detect_building
from bot.keyboard import VK
from bot.minimap import CacheBearing, bank_turn
from bot.movement import Movement
from bot.terrain import WaterEstimate, detect_water


class BuildingVisionTests(unittest.TestCase):
    def test_dark_screen_needs_visible_player_arrow(self):
        image = Image.new("RGB", (864, 686))
        self.assertEqual(detect_building(image), BuildingEstimate())
        draw = ImageDraw.Draw(image)
        draw.polygon([(799, 111), (794, 122), (804, 122)], fill="white")
        self.assertEqual(detect_building(image), BuildingEstimate(inside=True))
        draw.rectangle((645, 258, 747, 382), fill=(80, 95, 35))
        self.assertGreater(detect_building(image).exit_x, .7)

    def test_wall_needs_structure_and_turns_towards_open_ground(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 540, 450), fill=(95, 95, 95))
        self.assertIsNone(detect_building(image).turn_away)
        draw.rectangle((298, 218, 478, 415), fill=(40, 40, 40), outline="black", width=9)
        self.assertEqual(detect_building(image).turn_away, "D")
        self.assertEqual(detect_building(image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)).turn_away, "A")


class RiverVisionTests(unittest.TestCase):
    def test_map_requires_arrow_and_steers_away_from_river_on_right(self):
        image = Image.new("RGB", (1727, 1371), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        draw.rectangle((1616, 208, 1629, 264), fill=(49, 58, 24))
        self.assertIsNone(bank_turn(image))
        draw.polygon([(1599, 220), (1594, 231), (1604, 231)], fill="white")
        self.assertLess(bank_turn(image), -70)

    def test_water_at_feet_needs_more_than_a_single_gray_patch(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        draw.rectangle((285, 500, 568, 590), fill=(86, 87, 88))
        self.assertFalse(detect_water(image).risk)
        draw.rectangle((215, 410, 340, 550), fill=(86, 87, 88))
        self.assertTrue(detect_water(image).surrounded)

    def test_bright_combat_effect_in_front_is_not_water(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        draw.rectangle((345, 190, 520, 378), fill=(222, 230, 235))
        self.assertFalse(detect_water(image).risk)
        draw.rectangle((345, 190, 520, 378), fill=(86, 87, 88))
        self.assertTrue(detect_water(image).risk)


class BuildingMovementTests(unittest.TestCase):
    def setUp(self):
        self.controller = Movement(42)
        self.keyboard = Mock()
        self.cache = CacheBearing(30, 30, 0)
        self.water = WaterEstimate(False, 0, 0, 0, 0)

    def check_step(self, building, expected, key):
        self.keyboard.reset_mock()
        result = self.controller.step(self.keyboard, False, self.water, self.cache, building)
        self.assertEqual(result, expected)
        self.keyboard.hold.assert_called_once_with(VK[key])
        if expected == "move" or (expected == "cache_seek" and key == "W"
                                  and self.cache.distance >= 25):
            self.keyboard.release.assert_not_called()
        else:
            self.keyboard.release.assert_called_once_with(VK[key])

    def test_door_overrides_cache_and_requires_another_look(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(), "cache_seek", "W")
            self.check_step(BuildingEstimate(turn_away="A"), "building_avoidance", "A")
            self.check_step(BuildingEstimate(), "move", "W")

    def test_river_on_map_overrides_cache_before_water_is_visible(self):
        with patch.object(self.controller, "_wait", return_value=None):
            result = self.controller.step(self.keyboard, False, self.water, self.cache, inland=-66)
            self.assertEqual(result, "bank_turn")
            self.keyboard.hold.assert_called_once_with(VK["A"])
            self.assertLess(self.controller._wait.call_args.args[1], .3)
            self.check_step(BuildingEstimate(turn_away="D"), "building_avoidance", "D")

    def test_retrace_and_turn_away_after_crossing_threshold(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(), "cache_seek", "W")
            self.check_step(BuildingEstimate(inside=True), "building_retrace", "S")
            self.check_step(BuildingEstimate(), "building_avoidance", "D")

    def test_check_new_direction_before_chasing_cache_behind_player(self):
        self.cache = CacheBearing(30, -29, -3)
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(), "cache_seek", "A")
            self.check_step(BuildingEstimate(turn_away="D"), "building_avoidance", "D")

    def test_blocked_cache_does_not_trigger_blind_backstep(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(), "cache_seek", "W")
            self.controller.cache_progress_at -= 10
            self.check_step(BuildingEstimate(), "cache_stuck", "D")
            self.check_step(BuildingEstimate(turn_away="A"), "building_avoidance", "A")

    def test_indoor_start_requires_exit_in_front(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(True), "building_search", "D")
            self.check_step(BuildingEstimate(True, .83), "building_align", "D")
            self.check_step(BuildingEstimate(True, .50), "building_exit", "W")
            self.check_step(BuildingEstimate(), "move", "W")

    def test_stop_releases_turn_key(self):
        self.keyboard.stop_requested.return_value = True
        self.check_step(BuildingEstimate(turn_away="D"), "stop", "D")

    def test_require_clear_path_after_turning_away_from_river(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.water = WaterEstimate(True, .1, .95, .9, .4)
            self.check_step(BuildingEstimate(), "water_avoidance", "A")
            self.assertLessEqual(self.controller._wait.call_args.args[1], .45)
            self.water = WaterEstimate(False, .2, .37, .1, .07)
            self.check_step(BuildingEstimate(), "shore_scan", "A")
            self.water = WaterEstimate(False, .1, .01, .1, .05)
            self.check_step(BuildingEstimate(), "shore_escape", "W")
            self.check_step(BuildingEstimate(), "move", "W")

    def test_house_blocks_first_step_away_from_river(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.water = WaterEstimate(True, .9, .8, .2, .4)
            self.check_step(BuildingEstimate(), "water_avoidance", "D")
            self.water = WaterEstimate(False, .1, .01, .1, .05)
            self.check_step(BuildingEstimate(turn_away="A"), "building_avoidance", "A")

    def test_reverse_last_step_and_turn_instead_of_reentering_water(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.check_step(BuildingEstimate(), "cache_seek", "W")
            self.water = WaterEstimate(True, .8, .91, .2, .4, surrounded=True)
            self.check_step(BuildingEstimate(), "water_retrace", "S")
            self.water = WaterEstimate(False, .1, .01, .1, .05)
            self.check_step(BuildingEstimate(), "water_avoidance", "D")
            self.check_step(BuildingEstimate(), "shore_escape", "W")

    def test_only_try_clear_bank_when_already_in_water(self):
        with patch.object(self.controller, "_wait", return_value=None):
            self.water = WaterEstimate(True, .8, .8, .3, .7, surrounded=True)
            self.check_step(BuildingEstimate(), "shore_scan", "D")
            self.water = WaterEstimate(True, .3, .1, .1, .05, surrounded=True)
            self.check_step(BuildingEstimate(turn_away="A"), "building_avoidance", "A")
            self.check_step(BuildingEstimate(), "shore_climb", "W")
