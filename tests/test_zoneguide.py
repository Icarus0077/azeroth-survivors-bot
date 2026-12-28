"""Shared combat and collection policy for every normal solo zone."""

from dataclasses import replace
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from bot.bosses import BossRoute, ZONE_BOSSES
from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.memory import diagnose_run
from bot.minimap import CacheBudget, map_heading
from bot.movement import Movement
from bot.obstacles import Avoidance, NavigationMemory
from bot.terrain import WaterEstimate
from bot.vision import Card, PREFERRED_SPELLS, TextLine, choose_card
from bot.zoneguide import Guide, Reading, ZONES, decode, relative


EAST = (1, 0)
NORTH = (0, -1)
DRY = WaterEstimate(False, 0, 0, 0, 0)
SAMPLE = Reading("Feralas", None, 0, 0, 0, None, (9, 0), (0, 0), 0,
                 None, None, None, 11, (0, 17), 3)


class SharedRulesTests(unittest.TestCase):
    def test_in_every_zone_confirm_five_ordered_kills_and_resume_affordable_chest(self):
        self.assertEqual(len(ZONES[1:]), 13)
        self.assertEqual(set(ZONES[1:]), set(ZONE_BOSSES))
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                schedule = BossRoute(zone=zone)
                sample = replace(SAMPLE, zone=zone)
                budget = CacheBudget(19, 20, 0)
                self.assertIsNone(guide.chest(sample, EAST, 1, budget, 1))
                budget.observe(20, 20, 1)
                self.assertIsNone(guide.chest(sample, EAST, 2, budget, .5))
                for i, (_, name) in enumerate(ZONE_BOSSES[zone], 1):
                    fight = replace(sample, kind="boss" if i < 5 else "finalBoss",
                                    target=(12, 0), serial=i)
                    self.assertIsNone(guide.chest(fight, EAST, 2, budget, 1))
                    self.assertEqual(guide.course(fight, EAST, 2).forward, 0)
                    self.assertEqual(schedule.confirm_schedule(i)[0].boss, name)
                    self.assertEqual(schedule.confirm_schedule(i), ())
                    self.assertEqual(guide.chest(sample, EAST, 3, budget, 1).forward, 9)
                budget.invalidate()
                self.assertIsNone(guide.chest(sample, EAST, 4, budget, 1))
                self.assertIsNone(schedule.current)

    def test_world_bearing_when_facing_north(self):
        self.assertEqual(relative(EAST, NORTH).right, 1)
        self.assertEqual(relative(NORTH, EAST).right, -1)

    def test_arrow_hub_is_the_pivot_even_near_a_guardian_flag(self):
        image = Image.new("RGB", (1727, 1371), (44, 60, 16))
        draw = ImageDraw.Draw(image)
        draw.rectangle((1576, 223, 1588, 240), fill=(200, 30, 20))
        draw.polygon(((1589, 237), (1600, 221), (1601, 237)), fill=(225, 228, 230))
        draw.ellipse((1592, 236, 1599, 243), fill=(18, 22, 48))
        heading = map_heading(image)
        self.assertIsNotNone(heading)
        self.assertGreater(heading[0], .1)
        self.assertLess(heading[1], -.9)

    def test_blocked_or_failed_cache_yields_to_another_then_resumes(self):
        guide = Guide()
        wallet = CacheBudget(50, 20, 10)
        guide.blocked_chest(SAMPLE, 1)
        self.assertEqual(guide.chest(SAMPLE, EAST, 11, wallet, .9).right, 17)
        self.assertEqual(guide.chest(SAMPLE, EAST, 22, wallet, .9).forward, 9)
        guide.terrain.remember(EAST, "A", 22, boundary=True)
        self.assertEqual(guide.chest(SAMPLE, EAST, 23, wallet, .9).right, 17)

    def test_saturated_cache_ids_do_not_blacklist_other_chests(self):
        guide = Guide()
        wallet = CacheBudget(50, 20, 10)
        first = replace(SAMPLE, cache_id=65535)
        guide.blocked_chest(first, 10, relative(first.cache, NORTH), NORTH)
        moved = replace(first, position=(2, 1), cache=(-2, 16), alternate=(7, -1))
        self.assertEqual(guide.chest(moved, EAST, 12, wallet, 1).right, 16)
        moved = replace(moved, cache=(7, -1), alternate=(-2, 16))
        guide.blocked_chest(moved, 13, relative(moved.alternate, NORTH), NORTH)
        self.assertEqual(guide.chest(moved, EAST, 15, wallet, 1).right, -1)

    def test_world_guidance_is_not_trapped_by_old_minimap_stalls_at_spawn(self):
        guide = Guide()
        old = NavigationMemory(obstacle_radius=30, boundary_radius=44)
        old.x, old.y = 3, -2
        old.remember(EAST, "A", 1)
        old.x, old.y = 43, 24
        old.remember(EAST, "D", 1, boundary=True)
        old.x = old.y = 0
        self.assertIsNotNone(old.avoid(EAST, 2))
        self.assertIsNone(old.avoid(EAST, 2, nearby_edges_only=True))
        self.assertFalse(guide.rear_blocked(SAMPLE, (-1, 0), old, 2))
        old.x, old.y = 35, 18
        self.assertTrue(old.avoid(EAST, 3, nearby_edges_only=True).boundary)
        self.assertTrue(guide.rear_blocked(SAMPLE, (-1, 0), old, 3))
        guide.terrain.remember(EAST, "A", 3)
        self.assertIsNotNone(guide.guard(SAMPLE, EAST, NavigationMemory(), 4))

    def test_stale_frame_loses_position_but_not_target(self):
        guide = Guide()
        foe = replace(SAMPLE, serial=9, kind="elite", target=(2, 0))
        self.assertEqual(guide.observe(foe, 10), foe)
        self.assertIsNone(guide.observe(None, 11))
        self.assertIsNone(guide.observe(foe, 12))
        self.assertEqual(guide.last.serial, 9)
        self.assertEqual(guide.observe(replace(foe, tick=4), 13).serial, 9)
        self.assertIsNone(decode(Image.new("RGB", (1727, 1371))))

    def test_addon_restart_keeps_run_totals_and_discards_old_coordinates(self):
        guide = Guide()
        guide.observe(replace(SAMPLE, serial=2, kills=1, totems=122), 1)
        guide.terrain.remember(EAST, "A", 1, boundary=True)
        after = guide.observe(replace(SAMPLE, serial=1, kills=0, totems=12, tick=4), 2)
        self.assertEqual((after.serial, after.kills, after.totems), (3, 1, 122))
        self.assertFalse(guide.terrain.blocked)
        later = guide.observe(replace(SAMPLE, serial=1, kills=1, totems=24, tick=5), 3)
        self.assertEqual((later.serial, later.kills, later.totems), (3, 2, 134))

    def test_steers_away_at_melee_range_and_uses_a_larger_arc_while_hurt(self):
        guide = Guide()
        for kind in ("guardian", "elite", "boss", "finalBoss"):
            foe = replace(SAMPLE, kind=kind, target=(4, 0))
            self.assertLess(guide.course(foe, EAST, 2).forward, 0)
            foe = replace(foe, target=(14, 0))
            self.assertLess(guide.course(foe, EAST, 2, retreating=True).forward, 0)
            self.assertGreater(guide.course(foe, EAST, 2).forward, 0)
            self.assertGreater(guide.course(replace(foe, target=(26, 0)), EAST, 2).forward, .9)

    def test_edge_behind_the_player_changes_close_retreat_to_side_step(self):
        guide = Guide()
        guide.terrain.remember((-1, 0), "D", 1, boundary=True)
        course = guide.course(replace(SAMPLE, kind="boss", target=(2, 0)), EAST, 2)
        self.assertEqual(course.forward, 0)
        self.assertEqual(abs(course.right), 1)

    def test_tether_overrides_approach_even_beyond_normal_spell_range(self):
        guide = Guide()
        foe = replace(SAMPLE, kind="boss", target=(24, 0))
        self.assertGreater(guide.course(foe, EAST, 1).forward, 0)
        self.assertLess(guide.course(foe, EAST, 1, escape=True).forward, 0)
        self.assertLessEqual(guide.course(foe, EAST, 1, retreating=True).forward, 0)
        movement = Movement(1)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(Mock(), False, DRY, relative(EAST, EAST),
                                           focus_enemy=True, escape=True), "attack_escape")

    def test_obstacle_near_boundary_cannot_erase_the_edge(self):
        guide = Guide()
        guide.terrain.remember(NORTH, "D", 10, boundary=True)
        guide.terrain.remember(NORTH, "D", 11)
        self.assertTrue(guide.terrain.avoid(NORTH, 620).boundary)

    def test_edge_during_fast_dodge_never_holds_forward_into_corner(self):
        movement, keyboard = Movement(1), Mock()
        edge = Avoidance((-1, 0), True, "D")
        movement.walked_forward = True
        with patch.object(movement, "_wait", return_value=None):
            action = movement.step(keyboard, False, DRY, None, heading=EAST,
                                   avoidance=edge, orange=OrangeHazard(True, underfoot=.6),
                                   focus_enemy=True, course=relative(EAST, EAST))
        self.assertEqual(action, "orange_inland")
        keyboard.hold.assert_any_call(VK["S"])
        self.assertNotIn(VK["W"], [c.args[0] for c in keyboard.hold.call_args_list])

    def test_wide_roam_returns_toward_origin_and_known_corner_beats_pursuit(self):
        guide = Guide()
        far = replace(SAMPLE, position=(45, 0))
        self.assertIsNone(guide.guard(far, EAST, NavigationMemory(), 10))
        self.assertEqual(guide.roam_turn(far, EAST), "D")
        self.assertIsNone(guide.roam_turn(far, (-1, 0)))
        guide.terrain.remember(EAST, "D", 10, boundary=True)
        guide.terrain.remember(NORTH, "A", 10, boundary=True)
        guard = guide.guard(far, (.707, -.707), NavigationMemory(), 12)
        self.assertTrue(guard.boundary)
        self.assertLess(guard.heading[0], 0)
        self.assertGreater(guard.heading[1], 0)

    def test_return_to_centre_cannot_interrupt_healing_or_chest_at_feralas_pillar(self):
        movement, keyboard = Movement(1), Mock()
        far = replace(SAMPLE, position=(36.5, 31.5))
        turn = Guide.roam_turn(far, EAST)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, DRY, None, roam_turn=turn),
                             "roam_inward")
            keyboard.hold.assert_any_call(VK["W"])
            self.assertEqual(movement.boundary_phase, 0)
            self.assertEqual(movement.step(keyboard, False, DRY, None, health=.28, roam_turn=turn),
                             "critical_retreat_turn")
            self.assertEqual(movement.step(keyboard, False, DRY, relative((12, 0), EAST),
                                           health=.95, roam_turn=turn), "cache_seek")
            guard = Avoidance((-1, 0), True, "D")
            self.assertEqual(movement.step(keyboard, False, DRY, None, heading=EAST,
                                           avoidance=guard, health=.28, roam_turn=turn),
                             "memory_avoid_turn")

    def test_goal_and_spacing_come_from_saved_preferences(self):
        guide = Guide.from_memory({"user_goals": {"totems_per_run": 123, "totem_spacing_meters": 7}})
        sample = replace(SAMPLE, totems=100, last_totem=(-6, 0), last_gap=12, cooldown=.6)
        guide.observe(sample, 10)
        self.assertTrue(guide.needs_totems(930, 960))
        route = guide.course(sample, EAST, 10)
        self.assertAlmostEqual(math.hypot(6+5*route.forward, 5*route.right), 7)
        default = Guide().course(sample, EAST, 10)
        self.assertAlmostEqual(math.hypot(6+5*default.forward, 5*default.right), 5)
        guide.observe(replace(sample, totems=123, tick=4), 11)
        self.assertFalse(guide.needs_totems(940, 960))
        self.assertIsNotNone(guide.course(replace(sample, cooldown=6), EAST, 11))
        self.assertIsNone(guide.course(replace(sample, cooldown=None), EAST, 11))
        self.assertEqual(Guide.from_memory({"user_goals": {"totems_per_run": -1,
                                                             "totem_spacing_meters": math.nan}}).goal, 100)

    def test_early_cooldown_when_behind_does_not_override_healing(self):
        magma = Card(1, "Magma Totem", "COMMON", False, .28, .54)
        frost = Card(2, "Frost Shock", "LEGENDARY", False, .5, .54)
        heal = Card(3, "Healing Wave", "COMMON", False, .72, .54)
        lines = (TextLine("Rank 8 -10% cooldown", .28, .61, 1),
                 TextLine("Rank 8 +5% damage", .5, .61, 1),
                 TextLine("Rank 8 -4% cooldown", .72, .61, 1))
        build = set(PREFERRED_SPELLS)
        self.assertEqual(choose_card((magma, frost), 1, build, lines, 60, needs_totems=True), magma)
        self.assertEqual(choose_card((magma, frost, heal), 1, build, lines, 60, needs_totems=True), heal)

    def test_report_distinguishes_unmeasured_from_zero(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "events.jsonl"
            path.write_text("{}\n", encoding="utf-8")
            self.assertIsNone(diagnose_run(path)["totems"])
            events = [{"kind": "totems", "estimated": n, "goal": 100, "spacing_goal_m": 5,
                       "last_gap_m": gap} for n,gap in [(0,None),(2,4.5),(3,5.5)]]
            events.append({"kind":"foe_focus", "event":"slain", "confirmed_total":4})
            path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            report = diagnose_run(path)
            self.assertEqual(report["confirmed_focus_kills"], 4)
            self.assertEqual(report["totems"]["estimated"], 3)
            self.assertEqual(report["totems"]["mean_gap_m"], 5)
