"""Replay combat, recovery and interrupted chest approaches across all maps."""

from dataclasses import replace
import math
import unittest
from unittest.mock import Mock, patch

from bot.buildings import BuildingEstimate
from bot.hazards import EscapeWindow, OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBudget
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.zoneguide import ARCS, Guide, Reading, STEP_REACH, ZONES, dot, unit


EAST = (1, 0)
BASE = Reading(None, None, 0, 0, 0, None, None, (0, 0), 0,
               None, None, None, 65535, None, 0)


class AdaptiveRoutes(unittest.TestCase):
    def test_feralas_0422_clear_tangent_moves_off_the_bank_and_away_from_the_boss(self):
        for zone in ZONES[1:]:
            for side in (-1, 1):
                with self.subTest(zone=zone, side=side):
                    player = replace(BASE, zone=zone, kind="boss", serial=2,
                                     position=(-34.75, side*15), target=(6.25, -10.25*side),
                                     last_totem=(3., -27.75*side), cooldown=.5)
                    guide = Guide()
                    heading = unit((-.99, .15*side))
                    route = guide.course(player, heading, 1, escape=True, swarm=True)
                    hx, hy = heading
                    path = (route.forward*hx - route.right*hy, route.forward*hy + route.right*hx)
                    self.assertLess(dot(player.position, path), 0)
                    self.assertLess(dot(player.target, path), 0)
                    guide.terrain.remember(path, "D", 1, boundary=True)
                    retry = guide.course(player, heading, 1.1, escape=True, swarm=True)
                    if retry:
                        self.assertIsNone(guide.terrain.avoid(
                            (retry.forward*hx - retry.right*hy, retry.forward*hy + retry.right*hx), 1.1))

    def test_forward_arc_stays_nearer_casts_without_reversing_into_a_pack(self):
        for zone in ZONES[1:]:
            for side in (-1, 1):
                with self.subTest(zone=zone, side=side):
                    player = replace(BASE, zone=zone, last_totem=(-8, side*3), cooldown=.5, totems=50)
                    guide = Guide()
                    direct = guide.course(player, EAST, 1, escape=True, swarm=True)
                    curve = guide.course(player, EAST, 2, escape=True, swarm=True, skirt_totems=True)
                    self.assertGreaterEqual(curve.forward, .49)
                    self.assertGreater(side*curve.right, .8)
                    def end_distance(path):
                        return math.dist((5*path.forward, 5*path.right), player.last_totem)
                    self.assertLess(end_distance(curve), end_distance(direct))
                    # Fire, a close boss and a mapped edge all overrule the cast.
                    fire = OrangeHazard(risk=True, left=float(side < 0), right=float(side > 0),
                                        lanes=(float(side < 0), 0., float(side > 0)))
                    for sample, hazard in ((player, fire),
                                           (replace(player, kind="boss", target=(0, side*9)), OrangeHazard())):
                        flee = guide.course(sample, EAST, 3, escape=True, swarm=True,
                                            skirt_totems=True, hazard=hazard)
                        self.assertLessEqual(side*flee.right, 0)
                    guide.terrain.remember((curve.forward, curve.right), "A", 4, boundary=True)
                    safe = guide.course(player, EAST, 5, escape=True, swarm=True, skirt_totems=True)
                    self.assertIsNone(guide.terrain.avoid((safe.forward, safe.right), 5))

    def test_feralas_0825_stays_in_motion_past_a_pack_with_an_elite_inland(self):
        for zone in ZONES[1:]:
            for sign in (-1, 1):
                with self.subTest(zone=zone, sign=sign):
                    guide = Guide(cautious_zones=frozenset([zone]))
                    heading = unit((-.396, .918*sign))
                    a = replace(BASE, zone=zone, position=(-42., 9.*sign), tick=2,
                                kind="elite", serial=10, target=(31., 16.*sign))
                    guide.observe(a, 0)
                    b = guide.observe(replace(a, tick=10, target=(24.5, 13.*sign)), .8)
                    lanes = (.35, .524, .168)
                    crowd = OrangeHazard(melee_side="centre", lanes=lanes[::sign])
                    self.assertTrue(guide.outward(b, heading))
                    route = guide.course(b, heading, .8, escape=True, swarm=True, hazard=crowd)
                    self.assertGreater(route.forward, 0)
                    self.assertLess(route.right*sign, -.7)

                    def world(r):
                        x, y = heading
                        return r.forward*x - r.right*y, r.right*x + r.forward*y

                    path = world(route)
                    self.assertFalse(guide.outward(b, path))
                    distance = math.hypot(*b.target) - guide.closing_m - STEP_REACH*dot(path, unit(b.target))
                    self.assertGreaterEqual(distance, guide.combat_range(b))
                    self.assertEqual(guide.last.serial, 10)
                    for target, hazard in (((7., 4.*sign), crowd), (b.target, replace(crowd, risk=True))):
                        alternate = guide.course(replace(b, target=target), heading, .9, escape=True,
                                                 swarm=True, hazard=hazard)
                        if alternate:
                            self.assertLessEqual(dot(world(alternate), target), 1e-6)
                    guide.terrain.remember(path, "D", 1, boundary=True)
                    alternate = guide.course(b, heading, 1., escape=True, swarm=True, hazard=crowd)
                    if alternate:
                        self.assertIsNone(guide.terrain.avoid(world(alternate), 1))

    def test_feralas_0621_does_not_turn_back_into_the_pack_after_a_camera_turn(self):
        for zone in ZONES[1:]:
            for sign in (-1, 1):
                with self.subTest(zone=zone, sign=sign):
                    guide = Guide()
                    player = replace(BASE, zone=zone, position=(16.75*sign, -34.25), tick=255)
                    guide.observe(player, 0)
                    frame = guide.observe(replace(player, position=(18.25*sign, -34.25), tick=3), .4)
                    heading = unit((-.112*sign, -.994))
                    crowd = OrangeHazard(crowded_side="left" if sign > 0 else "right",
                                         lanes=(0., .024, 0.))
                    route = guide.course(frame, heading, .4, escape=True, swarm=True, hazard=crowd)
                    self.assertGreater(route.right*sign, .3)
                    self.assertGreaterEqual(route.forward, -1e-6)
                    # A blocked exit still outranks the visual clue.
                    path = (heading[0]*route.forward - heading[1]*route.right,
                            heading[1]*route.forward + heading[0]*route.right)
                    guide.terrain.remember(path, "A", .5, boundary=True)
                    alternate = guide.course(frame, heading, .6, escape=True, swarm=True, hazard=crowd)
                    if alternate:
                        arc = (heading[0]*alternate.forward - heading[1]*alternate.right,
                               heading[1]*alternate.forward + heading[0]*alternate.right)
                        self.assertIsNone(guide.terrain.avoid(arc, .6))
                    # Clutter alone never calls the player away from an ordinary route.
                    self.assertIsNone(Guide().course(BASE, EAST, 1, hazard=crowd))

    def test_escape_stride_requires_continuous_positions_and_a_fresh_tick(self):
        guide = Guide()
        start = replace(BASE, zone="Feralas")
        for i, (zone, pos, tick, expected) in enumerate((
                ("Feralas", (0, 0), 0, None), ("Feralas", (4, 0), 4, EAST),
                ("Feralas", (5, 0), 4, None), ("Feralas", (7, 0), 10, EAST),
                ("Duskwood", (11, 0), 15, None), ("Duskwood", (50, 0), 20, None))):
            guide.observe(replace(start, zone=zone, position=pos, tick=tick), i*.5)
            self.assertEqual(guide._stride, expected)
        guide.observe(None, 3)
        guide.observe(replace(start, zone="Duskwood", position=(53, 0), tick=29), 3.5)
        self.assertIsNone(guide._stride)

    def test_far_guardian_keeps_lock_without_vetoing_inward_group_escape(self):
        # Feralas 06:21 and 06:22, mirrored to test both flanks.
        for zone in ZONES[1:]:
            for sign in (-1, 1):
                with self.subTest(zone=zone, sign=sign):
                    guide = Guide()
                    foe = replace(BASE, zone=zone, kind="guardian", serial=5, tick=233,
                                  position=(-13.25, 40*sign), target=(44.5, -55*sign))
                    first = guide.observe(foe, 0)
                    route = guide.course(first, unit((-.43, -.9*sign)), 0, escape=True, swarm=True)
                    self.assertGreater(route.forward, .7)
                    self.assertGreater(route.right*sign, 0)
                    second = guide.observe(replace(foe, tick=243, position=(-15.25, 37.75*sign),
                                                   target=(48.25, -57.5*sign)), 1)
                    heading = unit((-1, .07*sign))
                    wall = "right" if sign > 0 else "left"
                    route = guide.course(second, heading, 1, escape=True, swarm=True, wall_side=wall)
                    self.assertLess(route.right*sign, 0)
                    x, y = heading
                    path = (route.forward*x - route.right*y, route.forward*y + route.right*x)
                    self.assertFalse(guide.outward(second, path))
                    self.assertEqual((guide.last.kind, guide.last.serial), ("guardian", 5))
                    # The ordinary no-approach rule still protects a nearby guardian.
                    near = replace(second, target=(8, -9*sign))
                    route = guide.course(near, heading, 2, escape=True, swarm=True, wall_side=wall)
                    path = (route.forward*x - route.right*y, route.forward*y + route.right*x)
                    self.assertLessEqual(dot(path, near.target), 1e-6)

    def test_pass_between_pack_and_pillar_then_override_stale_turn_when_front_closes(self):
        dry = WaterEstimate(False, 0, 0, 0, 0)
        for zone in ZONES[1:]:
            for sign, wall, mob in ((1, "right", "left"), (-1, "left", "right")):
                with self.subTest(zone=zone, wall=wall):
                    guide = Guide()
                    player = guide.observe(replace(BASE, zone=zone, kind="boss", serial=6,
                                                   target=(-10, 4*sign), tick=1), 0)
                    hazard = OrangeHazard(melee_side=mob)
                    route = guide.course(player, EAST, 0, escape=True, swarm=True,
                                         hazard=hazard, wall_side=wall)
                    self.assertAlmostEqual(route.forward, 1)
                    self.assertAlmostEqual(route.right, 0)
                    move, keys = Movement(1), Mock()
                    move.visual_turn = "D" if sign > 0 else "A"
                    move.visual_until, move.visual_steps = float("inf"), 1
                    pillar = BuildingEstimate(obstacle_turn=move.visual_turn, wall_side=wall)
                    with patch.object(move, "_wait", return_value=None):
                        action = move.step(keys, False, dry, None, pillar, orange=hazard,
                                           guided=True, escape=True, course=route, rear_blocked=True,
                                           heading=EAST, health=.4)
                    self.assertEqual(action, "obstacle_preview")
                    keys.hold.assert_called_once_with(VK["A" if sign > 0 else "D"])
                    self.assertEqual(guide.last.serial, 6)

    def test_swarm_exit_stays_straight_until_a_new_hazard_blocks_it(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                player = guide.observe(replace(BASE, zone=zone, tick=1), 0)
                first = guide.course(player, EAST, 0, escape=True, swarm=True)
                heading = (first.forward, first.right)
                player = guide.observe(replace(player, tick=6), .5)
                straight = guide.course(player, heading, .5, escape=True, swarm=True)
                self.assertAlmostEqual(straight.forward, 1)
                self.assertAlmostEqual(straight.right, 0)
                guide.terrain.remember(heading, "A", .6, boundary=True)
                other = guide.course(player, heading, .7, escape=True, swarm=True)
                self.assertLess(other.forward, .9)
                guide.observe(None, .8)
                self.assertIsNone(guide._exit_direction)

    def test_two_flanks_only_use_the_middle_if_clear(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                player = guide.observe(replace(BASE, zone=zone, tick=1), 0)
                hazard = OrangeHazard(melee_side="both")
                route = guide.course(player, EAST, 0, escape=True, swarm=True, hazard=hazard)
                self.assertAlmostEqual(route.forward, 1)
                crowded = replace(hazard, melee_side="surrounded")
                exit_path = guide.course(player, EAST, .2, escape=True, swarm=True, hazard=crowded)
                self.assertLess(exit_path.forward, .9)
                attack = replace(hazard, risk=True, ahead_red=.85, lanes=(.05, .95, .7))
                dodge = guide.course(player, EAST, .3, escape=True, swarm=True, hazard=attack)
                self.assertLess(dodge.right, -.5)

    def test_group_escape_uses_a_moving_diagonal_when_target_disappears(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                player = replace(BASE, zone=zone, position=(0, 0), kind=None, target=None)
                course = guide.course(player, EAST, 1, escape=True, swarm=True)
                self.assertGreater(course.forward, .5)
                self.assertGreater(abs(course.right), .3)

    def test_charge_can_exceed_walking_speed_but_never_carries_over_to_a_new_foe(self):
        for zone in ZONES[1:]:
            for kind in ("boss", "finalBoss"):
                with self.subTest(zone=zone, kind=kind):
                    guide = Guide()
                    foe = replace(BASE, zone=zone, kind=kind, serial=9, target=(25, 0), tick=251)
                    guide.observe(foe, 1)
                    for tick, distance in ((255, 18.5), (3, 4)):
                        current = guide.observe(replace(foe, target=(distance, 0), tick=tick), 2)
                        self.assertTrue(guide.boss_rush)
                        self.assertTrue(guide.incoming(current))
                        self.assertLessEqual(guide.course(current, EAST, 2).forward, 0)
                    guide.observe(replace(foe, tick=8), 3)
                    guide.observe(replace(foe, serial=10, target=(5, 0), tick=13), 3.5)
                    self.assertFalse(guide.boss_rush)

    def test_feralas_swarm_keeps_moving_to_the_clear_side_on_other_maps_too(self):
        # Measured vectors from the last seconds against Alzzin. Also mirror
        # them so the solution cannot depend on a fixed turn direction.
        for zone in ZONES[1:]:
            for sign in (-1, 1):
                with self.subTest(zone=zone, sign=sign):
                    guide = Guide()
                    player = replace(BASE, zone=zone, kind="boss", serial=9, position=(-8.25, -36*sign),
                                     target=(22, 12*sign))
                    heading = unit((-.2, -.98*sign))
                    hazard = OrangeHazard(True, .5, .25, .35, .19, .42, True, .25, "left",
                                          (0., .66, .43))
                    if sign < 0:
                        hazard = replace(hazard, left=.19, near_left=.42, right=.5, near_right=.25,
                                         melee_side="right", lanes=(.43, .66, 0.))
                    route = guide.course(player, heading, 1, escape=True, swarm=True, hazard=hazard)
                    self.assertGreater(route.forward, 0)
                    self.assertLess(route.right*sign, -.5)
                    x, y = heading
                    path = (route.forward*x - route.right*y, route.forward*y + route.right*x)
                    self.assertLessEqual(dot(path, player.target), 1e-6)
                    self.assertFalse(guide.outward(player, path))
                    guide.terrain.remember(path, "D", 1, boundary=True)
                    other = guide.course(player, heading, 2, escape=True, swarm=True, hazard=hazard)
                    if other:
                        alternate = (other.forward*x-other.right*y, other.forward*y+other.right*x)
                        self.assertIsNone(guide.terrain.avoid(alternate, 2))
                        self.assertLessEqual(dot(alternate, player.target), 1e-6)

    def test_only_recent_finished_runs_in_the_same_zone_adjust_range(self):
        death = {"zone": "Feralas", "outcome": "defeat", "defeat_cause": {"attack": "Melee"}}
        win = {"zone": "Feralas", "outcome": "victory"}
        history = [death, win, dict(death, zone="Elwynn Forest"), death, None, {},
                   dict(death, outcome="timeout"), dict(death, outcome="stopped_f8")]
        guide = Guide.from_memory({"runs": history})
        self.assertEqual(guide.cautious_zones, {"Feralas"})
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                foe = replace(BASE, zone=zone, kind="elite", target=(13, 0))
                route = guide.course(foe, EAST, 1)
                self.assertEqual(route.forward < 0, zone == "Feralas")
        # One of the two defeats is now older than the last three results.
        self.assertFalse(Guide.from_memory({"runs": history + [win]}).cautious_zones)
        self.assertFalse(Guide.from_memory({"runs": [death, dict(death, defeat_cause=None)]}).cautious_zones)

    def test_predict_closing_gap_across_tick_wrap_without_switching_targets(self):
        for zone in ZONES[1:]:
            for kind in ("elite", "guardian", "boss", "finalBoss"):
                with self.subTest(zone=zone, kind=kind):
                    guide = Guide()
                    foe = replace(BASE, zone=zone, kind=kind, serial=3, target=(17, 0), tick=250)
                    guide.observe(foe, 1)
                    close = guide.observe(replace(foe, target=(12.5, 0), tick=4), 2)
                    self.assertTrue(guide.incoming(close))
                    self.assertAlmostEqual(guide.closing_m, 3.6)
                    self.assertLess(guide.course(close, EAST, 2).forward, -.9)
                    self.assertEqual(guide.last.serial, 3)
                    far = guide.observe(replace(foe, tick=14), 3)
                    self.assertFalse(guide.incoming(far))
                    self.assertGreater(guide.course(far, EAST, 3).forward, .9)

    def test_no_prediction_from_another_life_reset_stale_or_noisy_measurement(self):
        foe = replace(BASE, zone="Feralas", kind="boss", serial=4, target=(17, 0), tick=4,
                      position=(23, 0), totems=60)
        close = replace(foe, target=(12, 0), tick=14)
        for sample, now in ((replace(close, serial=5), 2), (replace(close, zone="Duskwood"), 2),
                            (replace(close, position=(0, 0), last_totem=(0, 0)), 2),
                            (replace(close, tick=4), 1.1), (replace(close, tick=6), 1.2),
                            (replace(close, target=(16.75, 0)), 2), (close, 5), (None, 2)):
            with self.subTest(sample=sample, now=now):
                guide = Guide()
                guide.observe(foe, 1)
                self.assertFalse(guide.incoming(guide.observe(sample, now)))
                self.assertEqual(guide.closing_m, 0)
        guide = Guide()
        guide.observe(foe, 1)
        guide.observe(None, 1.4)
        self.assertFalse(guide.incoming(guide.observe(close, 2)))

    def test_regroup_only_after_a_clear_interval_without_damage(self):
        window = EscapeWindow()
        window.warning(1, "attack")
        self.assertFalse(window.can_regroup(2, 1.))
        self.assertFalse(window.can_regroup(3, None))
        self.assertFalse(window.can_regroup(3, .94))
        self.assertTrue(window.can_regroup(3, .95))
        window.close_enemy(3)
        self.assertFalse(window.can_regroup(4, 1.))
        window.damage(4, .45, True)
        self.assertFalse(window.can_regroup(9, 1.))
        self.assertTrue(window.active(9))
        self.assertFalse(window.active(10))

    def test_safe_arc_near_totems_never_preempts_a_new_attack_or_edge(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide = Guide()
                player = replace(BASE, zone=zone, last_totem=(0, 5), cooldown=.5)
                curve = guide.course(player, EAST, 1, escape=True, regroup=True)
                end = (5 * curve.forward, 5 * curve.right)
                self.assertAlmostEqual(math.dist(end, player.last_totem), 5)
                self.assertGreater(curve.forward, 0)
                danger = OrangeHazard(melee_side="right")
                self.assertLess(guide.course(player, EAST, 2, escape=True, regroup=True,
                                             hazard=danger).right, 0)
                boss = replace(player, kind="boss", target=(0, 8))
                self.assertLess(guide.course(boss, EAST, 2, escape=True, regroup=True).right, -.9)
                guide.terrain.remember((0, 1), "A", 2, boundary=True)
                self.assertLessEqual(guide.course(player, EAST, 3, escape=True, regroup=True).right, 0)

    def test_resume_same_cache_only_if_safe_affordable_visible_and_competitive(self):
        for zone in ZONES[1:]:
            with self.subTest(zone=zone):
                guide, wallet = Guide(), CacheBudget(30, 30, 1)
                a = replace(BASE, zone=zone, cache=(15, 0), alternate=(0, 16))
                b = replace(a, position=(0, 2), cache=(0, 14), alternate=(15, -2))
                self.assertEqual(guide.chest(a, EAST, 1, wallet, 1).forward, 15)
                self.assertIsNone(guide.chest(b, EAST, 2, wallet, .5))
                self.assertEqual(guide.chest(b, EAST, 6, wallet, 1).forward, 15)
                self.assertIsNone(guide.chest(replace(b, kind="elite"), EAST, 7, wallet, 1))
                closer = replace(b, cache=(0, 4))
                self.assertEqual(guide.chest(closer, EAST, 8, wallet, 1).right, 4)
                guide.terrain.remember((0, 1), "D", 8, boundary=True)
                self.assertEqual(guide.chest(b, EAST, 9, wallet, 1).forward, 15)
                self.assertIsNone(guide.chest(replace(b, alternate=None), EAST, 10, wallet, 1))
                self.assertIsNone(guide.chest(b, EAST, 17, wallet, 1))
                wallet.observe(29, 30, 18)
                self.assertIsNone(guide.chest(b, EAST, 19, wallet, 1))
                wallet.observe(30, 30, 20)
                guide.terrain.reset()
                self.assertEqual(guide.chest(b, EAST, 21, wallet, 1).right, 14)

    def test_curves_stay_clear_of_a_known_edge_and_the_boss_from_all_angles(self):
        for heading in ARCS:
            for dx, dy in ARCS:
                guide = Guide()
                player = replace(BASE, kind="boss", position=(37.5, 0), target=(20*dx, 20*dy),
                                 last_totem=(0, 5), cooldown=.6)
                guide.observe(player, 0)
                guide.terrain.remember(EAST, "A", 0, boundary=True)
                route = guide.course(player, heading, 1, escape=True, regroup=True)
                self.assertIsNotNone(route)
                x, y = heading
                path = (route.forward*x - route.right*y, route.forward*y + route.right*x)
                self.assertLessEqual(dot(path, player.target), 1e-6)
                self.assertIsNone(guide.terrain.avoid(path, 1))
                if route != guide.course(player, heading, 1, escape=True):
                    self.assertGreaterEqual(route.forward, -1e-6)
                    self.assertFalse(guide.outward(player, path))

    def test_short_moving_cache_correction_needs_clear_healthy_approach(self):
        dry = WaterEstimate(False, 0, 0, 0, 0)
        for vec, hp, outward, forward in (((15, 8), 1., False, True), ((15, 8), .90, False, False),
                                          ((15, 8), 1., True, False), ((5, 4), 1., False, False),
                                          ((5, 15), 1., False, False)):
            move, keys = Movement(1), Mock()
            cache = Guide().chest(replace(BASE, cache=vec), EAST, 1, CacheBudget(30, 20, 1), hp)
            with self.subTest(vec=vec, hp=hp, outward=outward), patch.object(move, "_wait", return_value=None):
                action = move.step(keys, False, dry, cache, health=hp, guided=True, outward=outward)
                self.assertEqual(action, "cache_seek")
                self.assertEqual(VK["W"] in [c.args[0] for c in keys.hold.call_args_list], forward)
                self.assertEqual(move.walked_forward, forward)
                if forward:
                    keys.release.assert_any_call(VK["W"])
