"""Reproduce the Feralas edge and escape decisions for every solo map."""

from dataclasses import replace
import math
import unittest
from unittest.mock import Mock, patch

from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBearing, CacheBudget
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
    def test_circle_yields_to_pack_locked_foe_and_chest_in_all_zones(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                g, nav, move, keys = Guide(), NavigationMemory(), Movement(1), Mock()
                p = replace(BASE, zone=zone, last_totem=(0, 0), totems=2, cooldown=4)
                g.observe(p, 0)
                self.assertTrue(g.can_circle(p, 0, nav))
                course = g.course(p, EAST, 0)
                with patch.object(move, "_wait", return_value=None):
                    options = dict(guided=True, heading=EAST, near_totems=True)
                    self.assertEqual(move.step(keys, False, DRY, None, course=course, **options),
                                     "totem_orbit")
                    held = [c.args[0] for c in keys.hold.call_args_list]
                    self.assertEqual(held, [VK["W"], VK["D"]])
                    keys.release.assert_not_called()
                    chest = CacheBearing(8, 8, 0)
                    escape = g.course(p, EAST, 1, escape=True)
                    self.assertEqual(move.step(keys, False, DRY, chest, escape=True,
                                               course=escape, **options), "attack_escape")
                    self.assertIsNone(move.totem_turn)
                    self.assertEqual(move.step(keys, False, DRY, chest, course=course, **options),
                                     "cache_seek")
                    enemy = replace(p, kind="boss", target=(6, 0))
                    self.assertFalse(g.can_circle(enemy, 2, nav))
                    self.assertLess(g.course(enemy, EAST, 2).forward, 0)
                    self.assertFalse(g.can_circle(replace(p, position=(40, 4)), 3, nav))
                    nav.remember((0, -1), "D", 4, boundary=True)
                    self.assertFalse(g.can_circle(p, 4, nav))

    def test_keep_totems_on_the_safe_side_of_a_boss_fight(self):
        g = Guide()
        foe = replace(BASE, kind="boss", target=(12, 0), last_totem=(0, -8), cooldown=3)
        route = g.course(foe, EAST, 1)
        self.assertLess(route.right, 0)
        self.assertLessEqual(route.forward, .4)
        retreat = g.course(foe, EAST, 2, escape=True)
        self.assertLess(retreat.forward, -.9)

    def test_no_continuous_turn_at_the_bank(self):
        move, keys = Movement(1), Mock()
        p = replace(BASE, last_totem=(0, 0), cooldown=3)
        with patch.object(move, "_wait", return_value=None):
            action = move.step(keys, False, DRY, None, guided=True, inland=15,
                               near_totems=True, course=Guide().course(p, EAST, 0))
        self.assertNotEqual(action, "totem_orbit")
        self.assertIsNone(move.totem_turn)

    def test_return_to_totems_after_recovery(self):
        move, keys = Movement(1), Mock()
        p = replace(BASE, last_totem=(0, 0), cooldown=3)
        with patch.object(move, "_wait", return_value=None):
            for hp, retreat in ((.88, False), (.87, True), (.94, True), (None, True), (.95, False)):
                action = move.step(keys, False, DRY, None, guided=True, near_totems=True,
                                   health=hp, course=Guide().course(p, EAST, 0))
                self.assertEqual(move.retreating, retreat)
                self.assertEqual(action == "totem_orbit", not retreat)

    def test_centre_uses_only_recent_nearby_casts_in_same_frame_of_reference(self):
        g = Guide()
        a = replace(BASE, last_totem=(0, 0), totems=2, cooldown=3)
        g.observe(a, 1)
        b = replace(a, position=(6, 0), totems=4, tick=10)
        g.observe(b, 2)
        self.assertEqual(g.totem_centre(b, 2), (-2, 0))
        # Moving the player must not move either of the two previous casts.
        c = replace(b, position=(4, 0), last_totem=(2, 0), tick=20)
        g.observe(c, 3)
        self.assertEqual(g.totem_centre(c, 3), (0, 0))
        self.assertEqual(g.totem_centre(c, 8), (2, 0))
        self.assertIsNone(g.totem_centre(replace(c, last_totem=(-32, 0)), 3))
        self.assertIsNone(g.totem_centre(replace(c, cooldown=None), 3))
        g.observe(replace(a, tick=30, totems=1), 4)
        self.assertFalse(g.casts)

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

    def test_boss_inside_escape_arc_keeps_moving_on_either_tangent(self):
        for zone in ZONES[1:]:
            for heading in ((0, 1), (0, -1)):
                with self.subTest(zone=zone, heading=heading):
                    foe = replace(BASE, zone=zone, kind="boss", position=(37.5, 0), target=(-7, 0))
                    guide = Guide()
                    route = guide.course(foe, heading, 1, escape=True)
                    self.assertAlmostEqual(route.forward, 1)
                    self.assertAlmostEqual(route.right, 0)
                    guide.terrain.remember(heading, "D", 1, boundary=True)
                    detour = guide.course(foe, heading, 2, escape=True)
                    self.assertLess(detour.forward, 0)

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

    def test_rapid_damage_triggers_immediate_escape_even_without_a_locked_enemy(self):
        far = replace(BASE, target=(12.42, 0), kind="elite")
        close = replace(far, target=(5.27, 0))
        self.assertTrue(Guide.quick_retreat(far, 1, .551))
        self.assertTrue(Guide.quick_retreat(close, .551, .503))
        self.assertFalse(Guide.quick_retreat(far, .551, .503))
        self.assertTrue(Guide.quick_retreat(close, 1, .83))
        self.assertTrue(Guide.quick_retreat(None, 1, .2))
        self.assertTrue(Guide.quick_retreat(BASE, 1, .2))
        self.assertFalse(Guide.quick_retreat(BASE, 1, .93))
        self.assertTrue(Guide.quick_retreat(BASE, 1, .92))
        self.assertTrue(Guide.quick_retreat(None, .90, .87))
        self.assertFalse(Guide.quick_retreat(None, None, .75))
        self.assertTrue(Guide.quick_retreat(close, .81, .78))
        self.assertFalse(Guide.quick_retreat(close, 1, None))

    def test_escape_from_a_close_enemy_without_returning_through_the_pack(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                p = replace(BASE, zone=zone, last_totem=(-6, 0), cooldown=2, cache=(7, 0))
                for side, sign in (("left", 1), ("right", -1)):
                    label = OrangeHazard(melee_side=side)
                    route = guide.course(p, EAST, 1, escape=True, hazard=label)
                    self.assertGreater(sign * route.right, .5)
                self.assertGreater(guide.course(p, EAST, 2, escape=True).forward, .9)
                # Feralas 08:00. Healing must not turn us back toward the boss.
                locked = replace(p, kind="boss", serial=6, position=(22.5, -6.5), target=(-15, -14.5))
                heading = unit((.76, .65))
                self.assertGreater(guide.course(locked, heading, 3, escape=True).forward, .9)
                self.assertLess(guide.course(locked, heading, 10).forward, 0)
                self.assertEqual(locked.serial, 6)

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
                near = replace(far, cooldown=5, last_totem=(-6, 0))
                self.assertLess(g.course(near, EAST, 2).forward, 0)
                self.assertIsNone(g.course(far, EAST, 2, retreating=True))
                foe = replace(far, kind="elite", target=(-5, 0))
                self.assertGreater(g.course(foe, EAST, 2).forward, .9)
                close = g.course(replace(far, last_totem=(-2, 0), cooldown=.5), EAST, 2)
                self.assertGreater(abs(close.right), .9)
                self.assertAlmostEqual(math.hypot(2+5*close.forward, 5*close.right), 5)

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
