"""Obstacle checks for the shared controller without sending keyboard events."""

from dataclasses import replace
import unittest
from unittest.mock import Mock, call, patch

import numpy as np
from PIL import Image, ImageDraw

from bot.buildings import BuildingEstimate, _close_slope, detect_building
from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.obstacles import Avoidance, ForwardProgress, NavigationMemory
from bot.terrain import WaterEstimate
from bot.zoneguide import Guide, Reading, ZONES


DRY = WaterEstimate(False, 0, 0, 0, 0)
CHEST = CacheBearing(8, 8, 0)
WALL = BuildingEstimate(obstacle_turn="D")
LOG = Reading("Feralas", None, 0, 0, 0, None, (18, 7), (21.75, -10.25),
              2, 0, (0, 0), 2, 1, None, 70)


class SolidRoutes(unittest.TestCase):
    def test_short_exit_from_feralas_turn_loop_keeps_edges_and_attacks_blocked(self):
        heading = (-.67, -.74)
        clear = OrangeHazard()
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide, nav = Guide(), NavigationMemory()
                foe = replace(LOG, zone=zone, kind="boss", serial=7, bosses=1,
                              target=(6.5, -3), position=(-.25, 4.25))
                guide.terrain.x, guide.terrain.y = -5.75, -1.75
                guide.terrain.remember((0, 1), "A", 0)
                a = guide.observe(foe, 1)
                self.assertIsNotNone(guide.guard(a, heading, nav, 1))
                self.assertFalse(guide.short_exit(a, heading, 1, nav, clear, pinned=True))
                b = guide.observe(replace(foe, tick=90), 3)
                self.assertTrue(guide.short_exit(b, heading, 3, nav, clear, pinned=True))
                self.assertFalse(guide.short_exit(b, (1, 0), 3, nav, clear, pinned=False))
                for threat in (OrangeHazard(risk=True), OrangeHazard(melee_side="centre"),
                               OrangeHazard(lanes=(0., .4, 0.)), OrangeHazard(ahead_red=.2)):
                    self.assertFalse(guide.short_exit(b, heading, 3, nav, threat, pinned=False))
                nav.remember(heading, "D", 3, boundary=True)
                self.assertFalse(guide.short_exit(b, heading, 3, nav, clear, pinned=False))
                nav.reset()
                guide.terrain.remember(heading, "A", 3)
                self.assertFalse(guide.short_exit(b, heading, 3, nav, clear, pinned=False))
                c = guide.observe(replace(foe, tick=100, position=(-3, 5)), 4)
                self.assertFalse(guide.short_exit(c, heading, 4, nav, clear, pinned=False))

    def test_short_exit_releases_w_before_another_read_and_rechecks_terrain(self):
        for kwargs in ({}, {"building": WALL}, {"water": WaterEstimate(True, 0, .8, 0, 0)},
                       {"orange": OrangeHazard(risk=True)}, {"outward": True},
                       {"avoidance": Avoidance((-1, 0), True, "A")}):
            move, keys = Movement(1), Mock()
            options = {"water": DRY, **kwargs}
            with self.subTest(kwargs=kwargs), patch.object(move, "_wait", return_value=None):
                action = move.step(keys, False, cache=CHEST, focus_enemy=True, heading=(1, 0),
                                   escape=True, guided=True, short_exit=True, **options)
                if kwargs:
                    self.assertNotEqual(action, "obstacle_exit")
                else:
                    self.assertEqual(action, "obstacle_exit")
                    keys.hold.assert_called_once_with(VK["W"])
                    keys.release.assert_called_once_with(VK["W"])

    def test_second_blocked_approach_at_log_jumps_once_in_each_zone(self):
        for zone in ZONES[1:]:
            guide, move, keys = Guide(), Movement(1), Mock()
            with self.subTest(zone=zone), patch.object(move, "_wait", return_value=None):
                first = guide.observe(replace(LOG, zone=zone), 7)
                retry = guide.repeated_stall(first, 7)
                self.assertFalse(retry)
                self.assertEqual(move.step(keys, False, DRY, None, guided=True,
                                           heading=(.88, -.47), obstacle_stall=True,
                                           repeated_stall=retry), "obstacle_backtrack")
                self.assertEqual(move.step(keys, False, DRY, None), "obstacle_turn")
                self.assertEqual(move.step(keys, False, DRY, None), "obstacle_detour")
                keys.reset_mock()
                second = guide.observe(replace(first, tick=130, position=(21.5, -10.25)), 13)
                options = dict(guided=True, heading=(.3, .95), obstacle_stall=True,
                               repeated_stall=guide.repeated_stall(second, 13))
                self.assertEqual(move.step(keys, False, DRY, None, **options), "obstacle_jump")
                self.assertEqual(keys.hold.call_args_list, [call(VK["W"]), call(VK["SPACE"])])
                self.assertEqual(keys.release.call_args_list, [call(VK["SPACE"]), call(VK["W"])])
                self.assertTrue(move.walked_forward)
                self.assertEqual(move.step(keys, False, DRY, None, **options), "obstacle_backtrack")

    def test_no_repeat_on_duplicate_frame_departure_timeout_or_hud_reset(self):
        guide = Guide()
        first = guide.observe(LOG, 1)
        self.assertFalse(guide.repeated_stall(first, 1))
        self.assertFalse(guide.repeated_stall(first, 2))
        guide.observe(replace(LOG, tick=90, position=(10, 0)), 3)
        self.assertFalse(guide.repeated_stall(guide.observe(replace(LOG, tick=100), 4), 4))
        self.assertFalse(guide.repeated_stall(guide.observe(replace(LOG, tick=240), 18), 18))
        reset = guide.observe(replace(LOG, tick=2, totems=1), 20)
        self.assertFalse(guide.repeated_stall(reset, 20))

    def test_jump_yields_to_hazards_combat_and_missing_navigation(self):
        for change in (dict(orange=OrangeHazard(True, ring=True)), dict(escape=True),
                       dict(health=.5), dict(focus_enemy=True), dict(outward=True),
                       dict(boundary_message=True), dict(heading=None), dict(guided=False),
                       dict(building=WALL), dict(building=BuildingEstimate(inside=True)),
                       dict(water=WaterEstimate(True, .3, .5, .2, 0)),
                       dict(avoidance=Avoidance((-1, 0), True, "D"))):
            move, keys = Movement(1), Mock()
            options = dict(water=DRY, cache=None, boundary_message=False, guided=True,
                           heading=(1, 0), obstacle_stall=True, repeated_stall=True)
            with self.subTest(change=change), patch.object(move, "_wait", return_value=None):
                move.step(keys, **(options | change))
                self.assertNotIn(call(VK["SPACE"]), keys.hold.call_args_list)

    def test_new_stall_does_not_hide_known_edge(self):
        guide, navigation = Guide(), NavigationMemory()
        sample = guide.observe(LOG, 7)
        navigation.remember((1, 0), "A", 7, boundary=True)
        guide.terrain.remember((1, 0), "D", 8)
        self.assertTrue(guide.guard(sample, (1, 0), navigation, 8).boundary)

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
        draw.rectangle((200, 315, 226, 427), fill=(255, 182, 91))
        draw.line((121, 382, 231, 376), fill=(242, 245, 191), width=6)
        for y in (221, 250, 278):
            draw.line((298, y, 560, y+5), fill=(255, 195, 40), width=7)
        self.assertIsNone(detect_building(image).obstacle_turn)

    def test_narrow_trunk_and_low_crate_on_either_side_of_the_lane(self):
        for shape in ("tree", "crate"):
            image = Image.new("RGB", (864, 686), (79, 103, 54))
            draw = ImageDraw.Draw(image)
            if shape == "tree":
                draw.polygon([(270, 166), (293, 166), (320, 320), (288, 320)], fill=(36, 50, 24))
                draw.polygon([(277, 231), (301, 231), (306, 257), (280, 257)], fill=(91, 120, 56))
                draw.line((282, 265, 231, 237), fill=(43, 55, 26), width=10)
            else:
                draw.rectangle((95, 337, 210, 456), fill=(51, 59, 25))
                for x in (132, 164, 188):
                    draw.line((x, 349, x+7, 444), fill=(34, 38, 19), width=6)
                for y in (344, 450):
                    draw.line((97, y, 219, y), fill=(82, 86, 52), width=9)
            for side, turn, scene in (("left", "D", image),
                                      ("right", "A", image.transpose(Image.Transpose.FLIP_LEFT_RIGHT))):
                with self.subTest(shape=shape, side=side):
                    detected = detect_building(scene)
                    self.assertEqual((detected.scenery, detected.wall_side, detected.obstacle_turn),
                                     (shape, side, turn))
                    self.assertIsNone(detect_building(scene, in_river=True).scenery)

    def test_blocked_escape_pivots_toward_clear_course_and_rechecks_before_moving(self):
        move, keys = Movement(1), Mock()
        with patch.object(move, "_wait", return_value=None) as wait:
            action = move.step(keys, False, DRY, None, guided=True, escape=True, rear_blocked=True,
                               obstacle_stall=True, orange=OrangeHazard(True, right=.9),
                               course=CacheBearing(1, -.8, .6))
            self.assertEqual(action, "orange_blocked_turn")
            keys.hold.assert_called_once_with(VK["D"])
            keys.reset_mock()
            move.step(keys, False, DRY, None, guided=True, escape=True, rear_blocked=True,
                      course=CacheBearing(1, -.8, .6))
            keys.hold.assert_called_once_with(VK["D"])
            wait.assert_called_with(keys, .5)
            keys.reset_mock()
            move.step(keys, False, DRY, None, guided=True, escape=True, rear_blocked=True,
                      course=CacheBearing(1, 1, 0))
            keys.hold.assert_called_once_with(VK["W"])

    def test_two_rows_of_warning_text_do_not_form_a_fence_or_hide_a_real_log(self):
        image = Image.new("RGB", (864, 686), (52, 68, 31))
        draw = ImageDraw.Draw(image)
        # Thin strokes merge into a dark horizontal edge after smoothing.
        for y in (227, 242):
            for x in range(285, 580, 7):
                draw.rectangle((x, y, x+1, y+11), fill=(239, 202, 160))
        self.assertIsNone(detect_building(image).obstacle_turn)
        draw.rectangle((395, 285, 685, 334), fill=(26, 34, 20))
        self.assertEqual(detect_building(image).obstacle_turn, "A")

    def test_wall_beside_open_lane_is_detected_before_a_head_on_collision(self):
        rng = np.random.default_rng(42)
        ground = rng.integers(50, 90, size=(686, 864, 3), dtype=np.uint8)
        y, x = np.indices((686, 320))
        wall = (90 + 15*np.sin(.07*x) + 6*np.cos(.05*y)).astype(np.uint8)
        ground[:, 544:] = wall[:, :, None]
        image = Image.fromarray(ground)
        for side, scene in (("right", image), ("left", image.transpose(Image.Transpose.FLIP_LEFT_RIGHT))):
            with self.subTest(side=side):
                self.assertEqual(detect_building(scene).wall_side, side)
                self.assertIsNone(detect_building(scene).obstacle_turn)
                self.assertIsNone(detect_building(scene, in_river=True).wall_side)
        ground[:, 544:] = 255
        self.assertIsNone(detect_building(Image.fromarray(ground)).wall_side)
        ground[:, 470:790] = wall[:, :, None]
        near = Image.fromarray(ground)
        self.assertEqual(detect_building(near).obstacle_turn, "A")
        self.assertEqual(detect_building(near.transpose(Image.Transpose.FLIP_LEFT_RIGHT)).obstacle_turn, "D")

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

    def test_stationary_turns_at_trunk_are_distinct_from_normal_camera_turns(self):
        tracker = ForwardProgress()
        pos = (5.5, -33.5)
        tracker.update(pos, 238, False)
        for tick, preview in ((243, True), (248, True), (248, True), (2, False)):
            self.assertIsNone(tracker.update(pos, tick, False, preview=preview))
        self.assertEqual(tracker.update(pos, 9, False, preview=True), 0)
        for tick in range(14, 54, 5):
            self.assertIsNone(tracker.update(pos, tick, False))
        for tick, x in ((60, 5.5), (65, 5.5), (70, 8), (75, 8), (80, 8),
                        (114, 8), (120, 8)):
            self.assertIsNone(tracker.update((x, -33.5), tick, False, preview=True))

    def test_breakout_counts_a_stationary_escape_pivot_only_with_an_obstacle_cue(self):
        point = (-15.25, 37.75)
        tracker = ForwardProgress()
        for tick in (233, 243, 250, 1):
            self.assertIsNone(tracker.update(point, tick, False, breakout=True))
        tracker.reset()
        for tick in (243, 250, 250):
            self.assertIsNone(tracker.update(point, tick, False, preview=True, breakout=True))
        self.assertEqual(tracker.update(point, 1, False, breakout=True), 0)
        self.assertIsNone(tracker.update(point, 8, False, preview=True, breakout=True))
        self.assertIsNone(tracker.update((-17, 35), 14, False, preview=True, breakout=True))

    def test_large_escape_turn_follows_the_open_flank_then_rechecks_before_walking(self):
        for wall, turn, right in (("right", "A", -.44), ("left", "D", .44)):
            move, keys = Movement(1), Mock()
            with self.subTest(wall=wall), patch.object(move, "_wait", return_value=None) as wait:
                action = move.step(keys, False, DRY, None, BuildingEstimate(wall_side=wall, obstacle_turn=turn),
                                   guided=True, escape=True, course=CacheBearing(1, -.9, right),
                                   rear_blocked=True, heading=(1, 0), health=.45)
                self.assertEqual(action, "obstacle_preview")
                keys.hold.assert_called_once_with(VK[turn])
                wait.assert_called_once_with(keys, .5)

    def test_turn_in_place_away_from_visible_trunk_before_rechecking_boundary(self):
        for side, turn in (("right", "A"), ("left", "D")):
            with self.subTest(side=side):
                move, keys = Movement(1), Mock()
                old = "D" if turn == "A" else "A"
                move.visual_turn, move.visual_steps = old, 3
                edge = Avoidance((0, 1 if old == "D" else -1), True, old)
                tree = BuildingEstimate(obstacle_turn=old, wall_side=side)
                with patch.object(move, "_wait", return_value=None):
                    result = move.step(keys, False, DRY, CHEST, tree, heading=(1, 0), avoidance=edge,
                                       preview_stall=True, rear_blocked=True, guided=True)
                    self.assertEqual(result, "obstacle_reorient")
                    keys.hold.assert_called_once_with(VK[turn])
                    self.assertEqual(move.visual_steps, 0)
                    keys.reset_mock()
                    result = move.step(keys, False, DRY, CHEST, heading=(1, 0),
                                       avoidance=edge, rear_blocked=True, guided=True)
                    self.assertEqual(result, "memory_avoid_turn")
                    keys.hold.assert_called_once_with(VK[old])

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
