"""Obstacle checks for the shared controller without sending keyboard events."""

import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from bot.buildings import BuildingEstimate, _close_slope, detect_building
from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.obstacles import ForwardProgress, NavigationMemory
from bot.terrain import WaterEstimate
from bot.zoneguide import Guide, Reading, ZONES


DRY = WaterEstimate(False, 0, 0, 0, 0)
CHEST = CacheBearing(8, 8, 0)
WALL = BuildingEstimate(obstacle_turn="D")


class SolidRoutes(unittest.TestCase):
    def test_pillar_and_low_log_in_both_directions(self):
        for colour in ((31, 65, 26), (58, 46, 31)):
            for shape in ("pillar", "log"):
                with self.subTest(colour=colour, shape=shape):
                    image = Image.new("RGB", (864, 686), (85, 110, 50))
                    draw = ImageDraw.Draw(image)
                    bounds = (434, 150, 525, 349) if shape == "pillar" else (395, 260, 685, 329)
                    draw.rectangle(bounds, fill=colour)
                    self.assertEqual(detect_building(image).obstacle_turn, "A")
                    self.assertEqual(detect_building(image.transpose(
                        Image.Transpose.FLIP_LEFT_RIGHT)).obstacle_turn, "D")
                    self.assertIsNone(detect_building(image, in_river=True).obstacle_turn)

    def test_open_ground_and_bright_beams_do_not_look_solid(self):
        image = Image.new("RGB", (864, 686), (75, 96, 42))
        self.assertIsNone(detect_building(image).obstacle_turn)
        draw = ImageDraw.Draw(image)
        for y in (221, 250, 278):
            draw.line((298, y, 560, y+5), fill=(255, 195, 40), width=7)
        self.assertIsNone(detect_building(image).obstacle_turn)

    def test_upright_texture_of_bank_vs_flat_ground(self):
        y, x = np.indices((210, 544))
        rng = np.random.default_rng(42)
        grain = rng.normal(0, 4, x.shape)
        bank = 80 + grain + 20*np.sin(.4*x + .04*y)
        ground = 80 + grain + 20*np.sin(.4*y + .04*x)
        self.assertIn(_close_slope(bank.astype(np.uint8)), ("A", "D"))
        self.assertIsNone(_close_slope(ground.astype(np.uint8)))
        self.assertIsNone(_close_slope(np.full_like(ground, 80, dtype=np.uint8)))

    def test_nearby_chest_is_reacquired_without_long_flank(self):
        move, keys = Movement(1), Mock()
        with patch.object(move, "_wait", return_value=None):
            self.assertEqual(move.step(keys, False, DRY, CHEST, WALL), "obstacle_preview")
            self.assertEqual(move.step(keys, False, DRY, CHEST), "cache_seek")
            self.assertEqual(move.last_cache_key, "W")

    def test_ground_attack_against_wall_uses_recent_clear_path_only(self):
        for rear_blocked in (True, False):
            move, keys = Movement(1), Mock()
            move.walked_forward = True
            with patch.object(move, "_wait", return_value=None):
                move.step(keys, False, DRY, None, WALL, orange=OrangeHazard(True, underfoot=.45),
                          guided=True, rear_blocked=rear_blocked)
                held = [c.args[0] for c in keys.hold.call_args_list]
                self.assertNotIn(VK["W"], held)
                self.assertEqual(VK["S"] in held, not rear_blocked)

    def test_hud_origin_reset_after_treasure_clears_old_obstacles(self):
        g = Guide()
        g.observe(Reading("Feralas", "elite", 1, 0, 0, (5, 0), None, (5, -41),
                          150, 9.5, (2, 1), 1, 0, None, 210), 10)
        g.terrain.remember((1, 0), "D", 10)
        after = g.observe(Reading("Feralas", None, 1, 1, 1, None, None, (0, 0),
                                  14, 0, (0, 0), 2, 0, None, 230), 12)
        self.assertEqual((after.totems, after.kills, after.serial), (150, 1, 1))
        self.assertFalse(g.terrain.blocked)
        later = g.observe(Reading("Feralas", "elite", 2, 1, 1, (1, 0), None, (9, -8),
                                  26, 5, (1, 2), 1, 0, None, 254), 14)
        self.assertEqual((later.totems, later.kills, later.serial), (162, 1, 2))

    def test_jostling_at_wall_with_turns_is_detected(self):
        tracker = ForwardProgress()
        for tick, x, walking in [(1, 0, False), (6, 1, True), (11, 1, False),
                                 (16, 0, True), (21, 0, False)]:
            self.assertIsNone(tracker.update((x, 0), tick, walking))
        self.assertEqual(tracker.update((1, 0), 26, True), 1)

    def test_warning_during_fight_never_holds_forward_against_wall(self):
        move, keys = Movement(1), Mock()
        with patch.object(move, "_wait", return_value=None):
            result = move.step(keys, False, DRY, CHEST, WALL, focus_enemy=True,
                               course=CacheBearing(1, 0, -1), orange=OrangeHazard(True, ring=True),
                               guided=True, health=.4, rear_blocked=True)
            self.assertEqual(result, "obstacle_preview")
            keys.hold.assert_called_once_with(VK["A"])

    def test_pass_obstacle_before_resuming_chest_in_all_zones(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                move, keys = Movement(1), Mock()
                guide = Guide()
                sample = Reading(zone, None, 0, 0, 0, None, (8, 0), (0, 0), 0,
                                 None, None, None, 1, None, 1)
                guide.observe(sample, 1)
                guide.terrain.remember((1, 0), "D", 1)
                guide.terrain.x = -9
                self.assertIsNotNone(guide.guard(sample, (1, 0), NavigationMemory(), 2))
                with patch.object(move, "_wait", return_value=None):
                    self.assertEqual(move.step(keys, False, DRY, CHEST, WALL), "obstacle_preview")
                    keys.hold.assert_called_once_with(VK["D"])
                    distant = CacheBearing(30, 30, 0)
                    self.assertEqual(move.step(keys, False, DRY, distant), "obstacle_pass")
                    move.pass_until = 0
                    self.assertEqual(move.step(keys, False, DRY, CHEST), "cache_seek")

    def test_no_blind_reverse_when_rear_is_blocked(self):
        move, keys = Movement(1), Mock()
        with patch.object(move, "_wait", return_value=None):
            self.assertEqual(move.step(keys, False, DRY, None, obstacle_stall=True,
                                       rear_blocked=True, guided=True), "obstacle_turn")
            self.assertNotIn(VK["S"], [call.args[0] for call in keys.hold.call_args_list])
            self.assertEqual(move.obstacle_steps, 2)

    def test_progress_across_fast_frames_and_tick_wrap(self):
        tracker = ForwardProgress()
        self.assertIsNone(tracker.update((1, 0), 247, False))
        self.assertIsNone(tracker.update((2, 0), 252, True))
        self.assertIsNone(tracker.update((1, 0), 1, True))
        self.assertEqual(tracker.update((2, 0), 6, True), 1)
        self.assertEqual(tracker.update((2, 0), 11, True), 0)

    def test_pause_fresh_frames_and_ordinary_travel_are_not_stalls(self):
        tracker = ForwardProgress()
        for pos, tick in [((0, 0), 1), ((0, 0), 1), ((0, 0), 2), ((0, 0), 55),
                          (None, None), ((0, 0), 65), ((2, 0), 72), ((4, 0), 81), ((6, 0), 88)]:
            self.assertIsNone(tracker.update(pos, tick, True))
        self.assertIsNone(tracker.update((6, 0), 95, False))
