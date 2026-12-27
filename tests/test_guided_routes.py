"""Reproduce the Feralas edge and escape decisions for every solo map."""

from dataclasses import replace
import math
import unittest
from unittest.mock import Mock, patch

from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBudget
from bot.movement import Movement
from bot.obstacles import NavigationMemory
from bot.terrain import WaterEstimate
from bot.vision import Card, TextLine, choose_card
from bot.zoneguide import Guide, Reading, ZONES, unit


EAST = (1, 0)
DRY = WaterEstimate(False, 0, 0, 0, 0)
BASE = Reading(None, None, 0, 0, 0, None, None, (0, 0), 0,
               None, None, None, 0, None, 0)


class GuidedRoutes(unittest.TestCase):
    def test_outward_boss_escape_and_cache_preference_in_all_zones(self):
        self.assertEqual(len(ZONES[1:]), 13)
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                g = Guide()
                player = replace(BASE, zone=zone, position=(45, 0), cache=(16, 0),
                                 alternate=(-22, 0))
                g.observe(player, 0)
                self.assertTrue(g.outward(player, EAST))
                self.assertFalse(g.outward(player, (-1, 0)))
                self.assertLess(g.course(player, EAST, 1).forward, 0)
                budget = CacheBudget(20, 20, 0)
                self.assertEqual(g.chest(player, EAST, 1, budget, 1).forward, -22)
                self.assertIsNone(g.chest(player, EAST, 1, budget, .5))
                # The player is between a boss and the outside. Leave on
                # a tangent instead of running outward or through the boss.
                for kind in ("elite", "boss", "guardian", "finalBoss"):
                    foe = replace(player, kind=kind, target=(-6, 0))
                    move = g.course(foe, EAST, 2, retreating=True)
                    self.assertAlmostEqual(move.forward, 0)
                    self.assertAlmostEqual(abs(move.right), 1)
                    self.assertTrue(g.rear_blocked(foe, EAST, NavigationMemory(), 2))
                    self.assertIsNone(g.chest(foe, EAST, 2, budget, 1))

    def test_corner_and_minimap_are_checked_on_candidate_paths(self):
        g, old = Guide(), NavigationMemory()
        g.terrain.remember(EAST, "A", 0, boundary=True)
        old.remember((0, -1), "D", 0, boundary=True)
        foe = replace(BASE, kind="boss", target=(-4, 0))
        route = g.course(foe, EAST, 1, retreating=True, navigation=old)
        self.assertAlmostEqual(route.forward, 0)
        self.assertGreater(route.right, .9)
        player = replace(BASE, cache=(0, -6), alternate=(0, 13))
        self.assertEqual(g.chest(player, EAST, 1, CacheBudget(21, 20, 0), 1, old).right, 13)

    def test_final_feralas_retrace_does_not_reverse_into_pack(self):
        # Position and locked target at 07:03, followed by the fast warning.
        warning = OrangeHazard(True, .05, .75, .35, .36, .26, ring=True)
        foe = replace(BASE, position=(10.5, 29.5), kind="boss", target=(-12, -3.75))
        heading = unit((.692, .722))
        g = Guide()
        route = g.course(foe, heading, 1, escape=True, hazard=warning)
        self.assertGreater(route.forward, 0)
        self.assertTrue(g.rear_blocked(foe, heading, NavigationMemory(), 1))
        move, keys = Movement(1), Mock()
        move.walked_forward = True
        with patch.object(move, "_wait", return_value=None):
            action = move.step(keys, False, DRY, None, orange=warning, guided=True,
                               course=route, heading=heading, health=.70)
        self.assertEqual(action, "orange_route")
        self.assertTrue(move.retreating)
        held = [c.args[0] for c in keys.hold.call_args_list]
        self.assertIn(VK["W"], held)
        self.assertNotIn(VK["S"], held)

    def test_live_boundary_never_yields_to_spacing_or_retreat(self):
        g, keys, move = Guide(), Mock(), Movement(1)
        foe = replace(BASE, target=(5, 0), kind="elite", last_totem=(-12, 0), cooldown=1.)
        route = g.course(foe, EAST, 0, retreating=True)
        with patch.object(move, "_wait", return_value=None):
            action = move.step(keys, True, DRY, None, heading=EAST, course=route,
                               guided=True, focus_enemy=True, health=.4)
        self.assertEqual(action, "boundary_backtrack")

    def test_feralas_health_drop_triggers_immediate_escape_with_valid_target(self):
        far = replace(BASE, target=(12.42, 0), kind="elite")
        close = replace(far, target=(5.27, 0))
        self.assertTrue(Guide.quick_retreat(far, 1, .551))
        self.assertTrue(Guide.quick_retreat(close, .551, .503))
        self.assertFalse(Guide.quick_retreat(far, .551, .503))
        self.assertFalse(Guide.quick_retreat(close, 1, .83))
        self.assertFalse(Guide.quick_retreat(None, 1, .2))
        self.assertFalse(Guide.quick_retreat(BASE, 1, .2))
        self.assertFalse(Guide.quick_retreat(close, 1, None))

    def test_injured_sharp_turn_gets_at_most_one_safe_follow_up(self):
        g = Guide()
        foe = replace(BASE, target=(5, 0), kind="elite")
        course = g.course(foe, EAST, 1, retreating=True)
        for danger in ("clear", "enemy", "edge"):
            move, keys, nav = Movement(1), Mock(), NavigationMemory()
            move.walked_forward = True
            with self.subTest(danger=danger), patch.object(move, "_wait", return_value=None):
                for step in range(3):
                    if step == 1 and danger == "edge":
                        nav.remember((-1, 0), "A", 0, boundary=True)
                    contact = replace(foe, target=(-3, 0)) if step and danger == "enemy" else foe
                    blocked = g.rear_blocked(contact, EAST, nav, step)
                    keys.reset_mock()
                    move.step(keys, False, DRY, None, guided=True, course=course,
                              focus_enemy=True, health=.35, rear_blocked=blocked)
                    held = [c.args[0] for c in keys.hold.call_args_list]
                    self.assertEqual(VK["S"] in held, step == 0 or (step == 1 and danger == "clear"))

    def test_missing_startup_packet_does_not_trigger_long_old_detour(self):
        g, old = Guide(), NavigationMemory()
        old.remember(EAST, "A", 0)
        g.observe(BASE, 1)
        self.assertIsNone(g.observe(BASE, 3))
        self.assertIsNone(g.guard(None, EAST, old, 3))
        self.assertIsNotNone(g.guard(None, EAST, old, 5))
        old.remember(EAST, "A", 1, boundary=True)
        self.assertTrue(g.guard(None, EAST, old, 3).boundary)

    def test_arc_closes_wide_gaps_without_overriding_flight_in_all_zones(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                g = Guide()
                far = replace(BASE, zone=zone, last_totem=(-15, 0), cooldown=2.8)
                path = g.course(far, EAST, 2)
                self.assertLess(path.forward, 0)
                self.assertGreater(abs(path.right), .3)
                self.assertAlmostEqual(math.hypot(path.forward, path.right), 1)
                self.assertLess(g.course(replace(far, cooldown=5), EAST, 2).forward, 0)
                self.assertIsNone(g.course(replace(far, cooldown=5, last_totem=(-6, 0)), EAST, 2))
                self.assertIsNone(g.course(far, EAST, 2, retreating=True))
                foe = replace(far, kind="elite", target=(-5, 0))
                self.assertGreater(g.course(foe, EAST, 2).forward, .9)
                self.assertGreater(g.course(replace(far, last_totem=(-2, 0),
                                                    cooldown=.5), EAST, 2).forward, 0)

    def test_cooldown_stays_relevant_after_100_and_healing_stays_first(self):
        g = Guide()
        g.observe(BASE, 0)
        for i in range(1, 4):
            g.observe(replace(BASE, tick=i, totems=100+2*i, last_gap=15), i)
        self.assertTrue(g.needs_totems(237, 1080))
        g.observe(replace(g.last, tick=4, last_gap=15), 4)
        self.assertEqual(len(g.gaps), 3)
        shock = Card(1, "Flame Shock", "EPIC", False, .28, .54)
        magma = Card(2, "Magma Totem", "COMMON", False, .50, .54)
        heal = Card(3, "Healing Wave", "COMMON", False, .72, .54)
        lines = (TextLine("+2 Targets", .28, .61, 1),
                 TextLine("-7% cooldown", .5, .61, 1),
                 TextLine("-4% cooldown", .72, .61, 1))
        self.assertEqual(choose_card((shock, magma), 1, set(), lines, 237, True), magma)
        self.assertEqual(choose_card((shock, magma, heal), 1, set(), lines, 237, True), heal)
        for i in range(5, 11):
            g.observe(replace(BASE, tick=i, totems=100+2*i, last_gap=5), i)
        self.assertFalse(g.needs_totems(300, 1080))
