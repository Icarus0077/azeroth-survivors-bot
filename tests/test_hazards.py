"""Avoid broad orange ground effects while ignoring armor and thin totem beams."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from bot.buildings import BuildingEstimate
from bot.hazards import (EscapeWindow, HealthWindow, OrangeHazard, detect_orange_hazard,
                         escape_reason, escape_warning)
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.vision import TextLine, Vision


class EarlyEscapeTests(unittest.TestCase):
    def test_two_small_hits_trigger_early_escape_but_a_heal_or_missing_bar_breaks_it(self):
        for middle, delay, flee in ((.97, .5, True), (.97, 2, False), (None, .5, False),
                                    (1., .5, False), (.99, .5, False)):
            flight = EscapeWindow()
            flight.damage(0, 1., False)
            flight.damage(.5, middle, False)
            self.assertEqual(flight.damage(.5+delay, .95, False), flee)
            self.assertEqual(flight.surrounded(1.1), flee)

    def test_skirt_nearby_totems_only_on_a_stable_forward_escape(self):
        flight = EscapeWindow()
        flight.warning(1, "swarm")
        self.assertFalse(flight.can_skirt_totems(2, 1.))
        self.assertFalse(flight.can_skirt_totems(3, .94))
        self.assertTrue(flight.can_skirt_totems(3, .95))
        self.assertFalse(flight.can_regroup(3, 1.))
        flight.damage(3.1, .83, True)
        self.assertFalse(flight.can_skirt_totems(6, 1.))
        self.assertTrue(flight.can_skirt_totems(7.5, 1.))
        flight.close_enemy(7.6)
        self.assertFalse(flight.can_skirt_totems(7.7, 1.))

    def test_pair_of_distant_labels_is_detected_before_either_name_grows(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        for x, y in ((110, 211), (110, 222), (610, 278)):
            for offset in range(0, 56, 8):
                draw.rectangle((x+offset, y, x+offset+2, y+7), fill=(230, 5, 5))
            seen = detect_orange_hazard(image)
            self.assertEqual(seen.group, x == 610)
            self.assertEqual(seen.melee_side, "both" if x == 610 else None)

    def test_runner_is_read_before_full_ocr_even_with_a_boss_warning(self):
        vision = Vision.__new__(Vision)
        vision.ocr = Mock(use_det=True, use_cls=True)
        vision.ocr.side_effect = [Mock(txts=("Break the tether!",), scores=(.98,)),
                                  Mock(txts=("Longtooth Runner",), scores=(.99,))]
        picture = Image.new("RGB", (1727, 1371))
        draw = ImageDraw.Draw(picture)
        draw.rectangle((390, 142, 559, 161), fill=(165, 5, 5))
        draw.rectangle((700, 470, 970, 485), fill=(240, 212, 178))
        lines = vision.alert_lines(picture)
        window = EscapeWindow()
        self.assertEqual(window.observe_alerts(0, lines, quick=True), "attack")
        self.assertTrue(window.runner_visible)
        self.assertTrue(window.surrounded(2.9))
        self.assertFalse(window.can_regroup(2, 1.))
        self.assertTrue(vision.ocr.use_det and vision.ocr.use_cls)

    def test_runner_reacts_to_small_hits_but_a_steady_portrait_does_not_repeat(self):
        flight = EscapeWindow()
        runner = (TextLine("Longtooth Runner", .275, .111, .99),)
        self.assertEqual(flight.observe_alerts(1, runner, quick=True), "runner")
        flight.observe_alerts(2, (), quick=True)
        self.assertIsNone(flight.observe_alerts(3, runner))
        self.assertFalse(flight.active(4.1))
        flight.damage(4.1, 1., False)
        self.assertTrue(flight.damage(4.4, .97, False))
        self.assertTrue(flight.surrounded(9.3))
        self.assertFalse(flight.can_regroup(5, 1.))
        flight.observe_alerts(5, (TextLine("Woodpaw Mongrel", .275, .111, .99),))
        self.assertFalse(flight.runner_visible)
        self.assertFalse(flight.surrounded(9.5))
        self.assertEqual(flight.observe_alerts(10, runner, quick=True), "runner")

    def test_two_distant_labels_start_breakout_before_either_is_large(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        for x, y, expected in ((120, 255, False), (120, 269, False), (230, 307, True)):
            for offset in range(0, 68, 9):
                draw.rectangle((x+offset, y, x+offset+2, y+10), fill=(230, 5, 5))
            seen = detect_orange_hazard(image)
            self.assertEqual(seen.group, expected)
            self.assertEqual(seen.melee_side, "left" if expected else None)

    def test_busy_flank_is_a_direction_hint_only_and_ignores_hud(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        for x in range(60, 300, 18):
            draw.rectangle((x, 540, x+8, 663), fill="white")
        self.assertIsNone(detect_orange_hazard(image).crowded_side)
        for x in range(60, 300, 18):
            draw.rectangle((x, 315, x+8, 464), fill=(160, 190, 225))
        seen = detect_orange_hazard(image)
        self.assertEqual(seen.crowded_side, "left")
        self.assertFalse(seen.risk or seen.group or seen.melee_side)

    def test_quick_swarm_banner_ignores_chat_and_restores_full_screen_reader(self):
        vision = Vision.__new__(Vision)
        vision.ocr = Mock(use_det=True, use_cls=True)
        def read_row(image, **options):
            self.assertEqual(options, {"use_det": False, "use_cls": False})
            vision.ocr.use_det = vision.ocr.use_cls = False
            return Mock(txts=("160 Swarm surrounds you!160",), scores=(.98,))
        vision.ocr.side_effect = read_row
        image = Image.new("RGB", (864, 686), "black")
        draw = ImageDraw.Draw(image)
        draw.rectangle((30, 550, 280, 562), fill=(240, 212, 178))
        self.assertEqual(vision.alert_lines(image), ())
        vision.ocr.assert_not_called()
        draw.rectangle((350, 251, 510, 257), fill=(240, 212, 178))
        self.assertEqual(escape_reason(vision.alert_lines(image)), "swarm")
        self.assertTrue(vision.ocr.use_det and vision.ocr.use_cls)
        vision.ocr.side_effect = None
        vision.ocr.return_value = Mock(txts=("Swarm surrounds you!",), scores=(.31,))
        self.assertEqual(vision.alert_lines(image), ())

    def test_swarm_survives_healing_and_ends_without_resetting_other_retreats(self):
        window = EscapeWindow()
        window.warning(1, "swarm")
        window.damage(2, 1., False)
        self.assertTrue(window.surrounded(4.99))
        self.assertFalse(window.can_regroup(4, 1.))
        window.damage(4, .45, True)
        self.assertTrue(window.surrounded(5))
        window.damage(7, .80, True)
        self.assertTrue(window.surrounded(11.99))
        self.assertFalse(window.surrounded(12))
        self.assertTrue(window.active(9))

    def test_runner_and_last_stand_require_live_hud(self):
        for text, x, y, expected in (("Longtooth Runner", .275, .111, "runner"),
                                     ("Gordunni Brute approaches!", .5, .346, "reinforcements"),
                                     ("Player refuses to fall!", .5, .368, "last_stand")):
            self.assertEqual(escape_reason((TextLine(text, x, y, .99),)), expected)
            self.assertIsNone(escape_reason((TextLine(text, .23, .86, 1.),)))
        self.assertIsNone(escape_reason((TextLine("Longtooth Runner", .275, .11, .45),)))
        self.assertIsNone(escape_reason((TextLine("Not a Runner", .275, .11, 1.),)))

    def test_group_exit_stays_active_for_the_whole_warning_but_expires_after_recovery(self):
        flight = EscapeWindow()
        flight.warning(0, "swarm")
        for t in (1, 3, 5):
            flight.damage(t, .93, False)
            self.assertTrue(flight.active(t))
            self.assertFalse(flight.can_regroup(t, 1.))
        self.assertFalse(flight.surrounded(6))
        self.assertFalse(flight.active(6))

    def test_two_large_enemy_labels_leave_only_the_centre_open(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        for x, y, width in ((100, 311, 145), (620, 340, 125), (368, 262, 120)):
            for offset in range(0, width, 12):
                draw.rectangle((x+offset, y, x+offset+3, y+23), fill=(230, 5, 5))
            if x == 620:
                sides = detect_orange_hazard(image)
                self.assertTrue(sides.flanked)
                self.assertFalse(sides.melee_ahead)
        crowded = detect_orange_hazard(image)
        self.assertTrue(crowded.flanked)
        self.assertTrue(crowded.melee_ahead)

    def test_hold_escape_across_heal_and_release_after_danger(self):
        flight = EscapeWindow()
        flight.damage(0, .45, True)
        flight.damage(1, .99, False)
        self.assertTrue(flight.active(5.9))
        self.assertFalse(flight.active(6))
        flight.warning(7, "runner")
        self.assertTrue(flight.active(9))
        flight.warning(9, "runner")
        self.assertFalse(flight.active(10))
        flight.close_enemy(11)
        flight.warning(12, "last_stand")
        self.assertTrue(flight.active(17))
        self.assertFalse(flight.active(18))

    def test_partial_group_warning_leads_to_early_breakout_and_never_shortens_it(self):
        approaching = TextLine("Warpwood Treant approaches!", .5, .347, .99)
        swarm = TextLine("Swarm surroundsyou!", .5, .37, .98)
        window = EscapeWindow()
        window.warning(1, escape_reason((approaching,)))
        self.assertTrue(window.surrounded(1))
        self.assertFalse(window.surrounded(5))
        self.assertEqual(escape_reason((approaching, swarm)), "swarm")
        window.warning(5, escape_reason((approaching, swarm)))
        window.warning(6, "reinforcements")
        self.assertTrue(window.surrounded(10.9))
        self.assertFalse(window.surrounded(11))

    def test_pair_of_smaller_labels_triggers_escape_but_a_subtitle_does_not(self):
        image = Image.new("RGB", (864, 686), (80, 95, 35))
        draw = ImageDraw.Draw(image)
        for x, y in ((170, 272), (170, 293), (627, 339)):
            for offset in range(0, 98, 10):
                draw.rectangle((x+offset, y, x+offset+3, y+15), fill=(230, 5, 5))
            seen = detect_orange_hazard(image)
            self.assertEqual(seen.group, x == 627)
            self.assertEqual(seen.melee_side, "both" if x == 627 else None)

    def test_world_labels_on_each_side_exclude_portrait_and_chat(self):
        for x, y, side in ((115, 311, "left"), (368, 250, "centre"), (610, 415, "right"),
                           (220, 74, None), (120, 565, None)):
            image = Image.new("RGB", (864, 686), (80, 95, 35))
            draw = ImageDraw.Draw(image)
            for offset in range(0, 130, 12):
                draw.rectangle((x+offset, y, x+offset+3, y+23), fill=(230, 5, 5))
            self.assertEqual(detect_orange_hazard(image).melee_side, side)
        draw.rectangle((250, 330, 470, 372), fill=(245, 5, 5))
        self.assertIsNone(detect_orange_hazard(image).melee_side)

    def test_group_warning_only_counts_in_centre(self):
        for warning in ("A pack hunts you!", "A swarm surrounds you!",
                        "A wall of foes closes in!", "A stampede charges through!"):
            with self.subTest(warning=warning):
                self.assertTrue(escape_warning((TextLine(warning, .5, .37, 1),)))
                self.assertFalse(escape_warning((TextLine(warning, .12, .86, 1),)))
        self.assertTrue(escape_warning((TextLine("A PACK", .5, .33, 1),
                                        TextLine("hunts YOU!", .5, .36, 1))))
        self.assertFalse(escape_warning((TextLine("A cache needs 470 gold", .5, .35, 1),)))

    def test_recent_hits_add_up_and_expire(self):
        hp = HealthWindow()
        hp.observe(1, 1.)
        hp.observe(1.6, .94)
        self.assertIsNone(hp.observe(1.7, None))
        self.assertEqual(hp.observe(2.2, .86), 1.)
        self.assertEqual(hp.observe(2.3, .86), .86)
        hp.observe(3, .99)
        self.assertEqual(hp.observe(5.1, .77), .77)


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

    def test_thin_red_boss_ring_around_feet_is_detected(self):
        width, height = self.image.size
        for color in ((235, 20, 20), (255, 100, 10)):
            self.image = Image.new("RGB", (width, height), (80, 95, 35))
            ImageDraw.Draw(self.image).ellipse(
                (.33 * width, .73 * height, .67 * width, .91 * height),
                outline=color, width=9)
            hazard = detect_orange_hazard(self.image)
            self.assertTrue(hazard.risk, color)
            self.assertTrue(hazard.ring, color)

    def test_partial_red_arc_ahead_on_the_right(self):
        ImageDraw.Draw(self.image).arc((386, 235, 540, 354), 0, 85,
                                       fill=(230, 15, 5), width=11)
        hazard = detect_orange_hazard(self.image)
        self.assertTrue(hazard.risk)
        self.assertEqual(hazard.safer_turn(), "A")

    def test_tether_banner_only_while_active(self):
        text = "Zevrim Thornhoof's tether drains you! Get away to"
        self.assertTrue(escape_warning((TextLine(text, .5, .35, 1),
                                        TextLine("break it!", .5, .37, 1))))
        self.assertFalse(escape_warning((TextLine(text, .15, .86, 1),)))

    def test_filled_red_attack_is_avoided_on_clear_side(self):
        width, height = self.image.size
        ImageDraw.Draw(self.image).rectangle(
            (.60 * width, .42 * height, .80 * width, .82 * height),
            fill=(235, 20, 20))
        hazard = detect_orange_hazard(self.image)
        self.assertTrue(hazard.risk)
        self.assertEqual(hazard.safer_turn(), "A")

    def test_red_boss_path_ahead_is_seen_before_reaching_feet(self):
        width, height = self.image.size
        ImageDraw.Draw(self.image).rectangle(
            (.43 * width, .53 * height, .57 * width, .65 * height),
            fill=(235, 20, 20))
        hazard = detect_orange_hazard(self.image)
        self.assertTrue(hazard.risk)
        self.assertGreater(hazard.ahead_red, .16)
        self.assertLess(hazard.underfoot, .27)


class OrangeMovementTests(unittest.TestCase):
    def setUp(self):
        self.movement = Movement(42)
        self.keyboard = Mock()
        self.dry = WaterEstimate(False, 0, 0, 0, 0)
        self.cache = CacheBearing(30, 30, 0)
        self.right_hazard = OrangeHazard(True, 0, 0, 0, .8, .7)

    def test_roaming_keeps_moving_between_screens_and_stops_for_warning(self):
        held = set()
        self.keyboard.hold.side_effect = held.add
        self.keyboard.release.side_effect = held.discard
        self.keyboard.release_all.side_effect = held.clear
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None), "move")
            self.assertEqual(held, {VK["W"]})
            self.movement.roam_phase_since -= 8
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None), "move")
            self.assertEqual(held, {VK["W"]})
            warning = OrangeHazard(True, underfoot=.5, ring=True)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=warning), "orange_retrace")
            self.assertEqual(held, set())

    def test_moves_while_steering_away_before_resuming_cache_or_elite(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, orange=self.right_hazard), "orange_evade")
            self.keyboard.hold.assert_any_call(VK["W"])
            self.keyboard.hold.assert_any_call(VK["A"])
            for _ in range(4):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                    focus_enemy=True), "orange_clear")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True), "foe_orbit")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache), "cache_seek")

    def test_retrace_only_first_step_into_orange(self):
        underfoot = OrangeHazard(True, 0, 0, .6, .8, .7)
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, self.cache)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_retrace")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_evade")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=underfoot), "orange_evade")
            for _ in range(4):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None),
                                 "orange_clear")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None), "move")

    def test_persistent_boss_warning_moves_straight_after_first_turn(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=self.right_hazard), "orange_evade")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=self.right_hazard), "orange_escape")
            self.keyboard.hold.assert_called_with(VK["W"])

    def test_wall_during_boss_warning_backtracks_and_changes_heading(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.step(self.keyboard, False, self.dry, None,
                               orange=self.right_hazard)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=self.right_hazard,
                                                obstacle_stall=True), "orange_blocked_retrace")
            self.keyboard.hold.assert_called_with(VK["S"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=self.right_hazard), "orange_blocked_turn")
            self.keyboard.hold.assert_any_call(VK["A"])
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, None,
                                                orange=self.right_hazard), "orange_escape")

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

    def test_ground_warning_takes_priority_over_boundary_recovery(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                orange=self.right_hazard), "orange_evade")

    def test_remembered_edge_guides_hazard_escape(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.movement.walked_forward = True
            self.assertEqual(self.movement.step(self.keyboard, True, self.dry, None,
                                                orange=OrangeHazard(True, underfoot=.5, ring=True),
                                                blocked_turn="A"), "orange_evade")
            self.keyboard.hold.assert_called_with(VK["A"])

    def test_retreat_stays_active_through_repeated_warnings(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                health=.5, orange=self.right_hazard), "orange_evade")
            self.assertTrue(self.movement.retreating)
            for _ in range(4):
                self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                    health=.6), "orange_clear")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                health=.6), "critical_retreat_turn")

    def test_critical_health_retreats_before_focusing_foe_or_cache(self):
        with patch.object(self.movement, "_wait", return_value=None):
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.7), "critical_retreat_turn")
            self.assertTrue(self.movement.retreating)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.95), "foe_orbit")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.02), "critical_retreat_turn")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.02), "critical_retreat_move")
            self.assertTrue(self.movement.retreating)
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.7), "critical_retreat_move")
            self.assertEqual(self.movement.step(self.keyboard, False, self.dry, self.cache,
                                                focus_enemy=True, health=.95), "foe_orbit")
            self.assertFalse(self.movement.retreating)
