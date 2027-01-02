"""Replay a synthetic solo run through the normal controller, without opening Brave."""

from contextlib import ExitStack, redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

from bot import run
from bot.bosses import ZONE_BOSSES
from bot.buildings import BuildingEstimate
from bot.hazards import OrangeHazard
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.vision import Card, Observation, TextLine, amulet_swap, movement_in_chat, survived_timer
from bot.zoneguide import Reading


class SoloRunTests(unittest.TestCase):
    def test_pillar_on_fifth_step_of_a_pack_escape_is_not_delayed_by_ocr(self):
        # Feralas 07:18. A stone pillar appeared on the first frame after
        # healing from the fourth hit. The next frame showed a ground attack.
        playing = Observation("playing", (), (), 1., "07:18", True)
        swarm = (TextLine("Swarm surrounds you!", .5, .347, .99),)
        open_ground, clear = BuildingEstimate(), OrangeHazard()
        pillar = BuildingEstimate(obstacle_turn="A")
        ring = OrangeHazard(risk=True, ring=True, near_left=.95, near_right=.69, underfoot=.35)
        for zone in ZONE_BOSSES:
            for hazard in (clear, ring):
                with self.subTest(zone=zone, ring=hazard.ring), tempfile.TemporaryDirectory() as root:
                    base = Reading(zone, "boss", 6, 5, 1, (-18, 0), None, (0, 0), 223,
                                   4.5, (-27, 0), 4.5, 4, None, 1)
                    frames = [replace(base, tick=1+i*5, position=(x, 0))
                              for i, x in enumerate((0, 3, 6, 9, 12, 15, 15))] + [None]
                    obs = [playing, replace(playing, state="defeat", health=None)]
                    path, _ = self.run_frames(Path(root), frames, obs,
                                              [.92, .87, .94, .88, .91, .91, None],
                                              banners=[swarm]*3,
                                              buildings=[open_ground]*5 + [pillar, open_ground, open_ground],
                                              hazards=[clear]*6 + [hazard, clear])
                    events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                    moves = [(e["step"], e["action"]) for e in events if e.get("action") and e.get("fast")]
                    self.assertEqual(moves[-2:], [(5, "obstacle_preview"),
                                                 (6, "orange_route" if hazard.risk else "attack_escape")])

    def test_approaching_boss_keeps_evasion_fast_even_on_a_heal(self):
        playing = Observation("playing", (), (), 1., "04:18", True)
        swarm = (TextLine("Swarm surrounds you!", .5, .347, .99),)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, "boss", 2, 1, 0, None, None, (0, 0), 120,
                               5, (0, 5), .7, 4, None, 10)
                frames = [replace(base, tick=10+i*5, target=(-d, 0), position=(i*2, 0))
                          for i, d in enumerate((28, 25, 22, 20, 17, 14))] + [None]
                obs = [playing, replace(playing, state="defeat", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [1., .96, .89, .97, 1., None],
                                          banners=[swarm]*3)
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e for e in events if e.get("fast") and e.get("action")]
                self.assertEqual([e["step"] for e in moves], [1, 2, 3, 4, 5])
                self.assertEqual([e["health"] for e in moves[-2:]], [.97, 1.])
                self.assertTrue(all(not e["skirt_allowed"] for e in moves))

    def test_follow_totem_curve_on_fresh_ticks_before_another_full_read(self):
        playing = Observation("playing", (), (), 1., "04:12", True)
        swarm = (TextLine("Swarm surrounds you!", .5, .347, .99),)
        clock = [100.]

        def screens():
            yield replace(playing, lines=swarm)
            clock[0] += 2.
            yield playing
            yield replace(playing, state="defeat", health=None)

        base = Reading("Feralas", "boss", 2, 1, 0, (-21, 0), None, (0, 0), 120,
                       5, (0, 6), .7, 4, None, 1)
        frames = [replace(base, tick=1+i*5, position=(i*2, 0)) for i in range(4)] + [None]
        with tempfile.TemporaryDirectory() as root, patch.object(run.time, "monotonic", lambda: clock[0]):
            path, _ = self.run_frames(Path(root), frames, screens(), [1., 1., 1., None])
            events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
            moves = [e for e in events if e.get("fast") and e.get("action")]
            self.assertEqual([e["step"] for e in moves], [1, 2])
            self.assertTrue(all(e["skirt_allowed"] and e["turn"] > 0 for e in moves))

    def test_group_disappears_behind_effects_but_exit_is_checked_before_the_next_hit(self):
        playing = Observation("playing", (), (), 1., "06:19", False)
        clear = OrangeHazard()
        group = OrangeHazard(melee_side="left", multiple_enemies=True)
        crowded = OrangeHazard(crowded_side="left")
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, None, 0, 0, 0, None, None, (0, 0), 120,
                               8, None, None, 4, None, 10)
                frames = [replace(base, tick=10+i*4, position=(i*2, 0)) for i in range(4)] + [None]
                obs = [playing, playing, replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [1., 1., 1., None],
                                          hazards=[clear, group, crowded, clear, clear])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e for e in events if e.get("action") and e.get("fast")]
                self.assertEqual([e["step"] for e in moves], [1, 2])
                self.assertEqual(moves[1]["crowded_side"], "left")
                self.assertGreater(moves[1]["turn"], 0)
                self.assertFalse(any(e["kind"] == "health_warning" for e in events))

    def test_runner_interrupts_loot_at_full_health_and_keeps_moving_during_hits(self):
        runner = (TextLine("Longtooth Runner", .275, .111, .99),)
        playing = Observation("playing", (), (), 1., "06:19", False, gold=200, cache_cost=20)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, None, 0, 0, 0, None, (8, 0), (0, 0), 120,
                               8, (0, 0), .7, 4, None, 10)
                frames = [replace(base, tick=10+i*4, position=(i*2, 0)) for i in range(9)] + [None]
                obs = [replace(playing, gold=0), replace(playing, lines=runner, health=.11),
                       replace(playing, state="defeat", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs,
                                          [1., .97, .73, .52, .35, .21, .12, .11, None],
                                          banners=[runner, runner, runner])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e for e in events if e.get("fast") and e.get("action")]
                self.assertEqual([e["step"] for e in moves], [1, 2, 3, 4, 5, 6, 7])
                self.assertTrue(all(not e["skirt_allowed"] for e in moves))
                self.assertTrue(all(e["swarm"] and e["runner"] and e["action"] == "attack_escape"
                                    for e in moves))
                self.assertEqual([e["reason"] for e in events if e["kind"] == "escape_warning"], ["runner"])
                self.assertFalse(any(e["kind"] == "cache_seek" for e in events))

    def test_two_small_hits_before_the_banner_interrupt_loot_in_every_zone(self):
        playing = Observation("playing", (), (), 1., "02:19", False, gold=200, cache_cost=20)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, None, 0, 0, 0, None, (6, 0), (0, 0), 30,
                               5, (0, 6), .7, 4, None, 1)
                frames = [replace(base, tick=i+1, position=(2*i, 0)) for i in range(3)] + [None]
                obs = [replace(playing, gold=0), replace(playing, health=.97, gold=0),
                       replace(playing, state="defeat", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [.97, .95, None])
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertTrue(any(e.get("fast") and e.get("action") == "attack_escape"
                                    and e["swarm"] and e["health"] == .95 for e in events))
                self.assertNotIn("cache_seek", [e["kind"] for e in events])

    def test_full_health_pack_after_level_up_interrupts_on_first_live_frame(self):
        cards = tuple(Card(i, name, "COMMON", False, x, .54) for i, name, x in (
            (1, "Magma Totem", .28), (2, "Lightning Bolt", .5), (3, "Searing Totem", .72)))
        menu = Observation("level_up", (), cards, None, None, False)
        playing = Observation("playing", (), (), 1., "01:07", False)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root, \
                    patch.object(run, "click_client", return_value=True):
                base = Reading(zone, None, 0, 0, 0, None, None, (0, 0), 25,
                               8, (0, 0), .7, 4, None, 50)
                frames = [base, None, replace(base, tick=51), None]
                obs = [playing, menu, replace(playing, state="victory", health=None)]
                swarm = (TextLine("Swarm surrounds you!", .5, .347, .99),)
                path, _ = self.run_frames(Path(root), frames, obs, [None, 1.],
                                          picture=Mock(width=1000, height=800), banners=[swarm])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([e["action"] for e in events if e.get("after_choice") and e.get("swarm")],
                                 ["attack_escape"])

    def test_empty_health_bar_does_not_send_another_escape_before_defeat(self):
        playing = Observation("playing", (), (), .30, "05:23", False)
        foe = Reading("Feralas", "elite", 3, 2, 1, (5, 0), None, (1, 0), 180,
                      9, (0, 5), .7, 65535, None, 168)
        with tempfile.TemporaryDirectory() as root:
            path, _ = self.run_frames(Path(root), [foe, replace(foe, tick=187), None],
                                      [playing, replace(playing, health=0., timer="05:25"),
                                       replace(playing, state="defeat", health=None)], [0., None])
            events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
            empty = next(i for i, e in enumerate(events) if e.get("health") == 0)
            self.assertFalse(any(e.get("action") for e in events[empty:]))

    def test_injured_shaman_leaves_on_first_live_frame_after_choice_only(self):
        playing = Observation("playing", (), (), .32, "05:22", False)
        cards = tuple(Card(i, name, "COMMON", False, x, .54) for i, name, x in (
            (1, "Magma Totem", .28), (2, "Lightning Bolt", .5), (3, "Searing Totem", .72)))
        menu = Observation("level_up", (), cards, None, None, False)
        for zone in ZONE_BOSSES:
            for tick, hp, live in ((168, .30, True), (148, .30, False), (168, None, False), (168, 0., False)):
                with self.subTest(zone=zone, tick=tick, hp=hp), tempfile.TemporaryDirectory() as root, \
                        patch.object(run, "click_client", return_value=True):
                    base = Reading(zone, None, 3, 3, 1, None, (2, 0), (-24.75, -22.75), 183,
                                   9, (1, 0), 3.3, 65535, None, 148)
                    resumed = replace(base, tick=tick, position=(-23.75, -23.))
                    frames = [base, None, resumed, None]
                    obs = [playing, menu]
                    if not live:
                        obs.append(replace(menu, cards=()))
                    obs.append(replace(playing, state="victory", health=None))
                    path, _ = self.run_frames(Path(root), frames, obs, [None, hp],
                                              picture=Mock(width=1000, height=800))
                    events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                    self.assertEqual([e["action"] for e in events if e.get("after_choice")],
                                     ["attack_escape"] if live else [])
                    self.assertFalse(any(e["kind"] == "cache_seek" for e in events))

    def test_runner_and_sudden_loss_prevent_backing_into_pack_before_second_label(self):
        runner = (TextLine("Longtooth Runner", .27, .11, 1.),)
        playing = Observation("playing", runner, (), .93, "05:19", False)
        wall = BuildingEstimate(wall_side="right", obstacle_turn="A")
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                foe = Reading(zone, "elite", 3, 2, 1, (-20, 0), None, (0, 0), 180,
                              9, (0, 5), .7, 65535, None, 130)
                frames = [foe, replace(foe, tick=135, position=(4, 0)), None]
                obs = [playing, replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [.61, None],
                                          buildings=[BuildingEstimate(), wall, BuildingEstimate()])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [(e["action"], e["swarm"]) for e in events if e.get("action") and e.get("fast")]
                self.assertEqual(moves, [("obstacle_preview", True)])

    def test_fading_totem_is_not_a_second_level_up_after_a_slow_read(self):
        cards = (Card(1, "Magma Totem", "COMMON", False, .28, .54),
                 Card(2, "Stormstrike", "RARE", True, .50, .54),
                 Card(3, "Flame Shock", "COMMON", True, .72, .54))
        menu = Observation("level_up", (), (), None, "00:56", False)
        clock = [100.]

        def screens():
            yield menu
            clock[0] += 1.6
            yield replace(menu, cards=cards)
            clock[0] += 1.3
            yield replace(menu, cards=cards[:1])
            clock[0] += 1.2
            yield replace(menu, state="victory")

        with tempfile.TemporaryDirectory() as root, patch.object(run.time, "monotonic", lambda: clock[0]), \
                patch.object(run, "click_client", return_value=True) as click:
            path, _ = self.run_frames(Path(root), [None]*4, screens(), picture=Mock(width=1000, height=800))
            click.assert_called_once_with(1, 280, 432)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["totem_cards"]["offers"], 1)

    def test_weak_spell_offer_uses_visible_reroll_before_choosing(self):
        cards = (Card(1, "Earth Shock", "COMMON", True, .28, .54),
                 Card(2, "Lightning Bolt", "UNCOMMON", False, .50, .54),
                 Card(3, "Flame Shock", "COMMON", True, .72, .54))
        button = TextLine("Reroll 3", .68, .82, 1)
        offer = Observation("level_up", (button,), cards, None, None, False)
        victory = Observation("victory", (), (), None, "00:04", False)
        picture = Mock(width=1000, height=800)
        with tempfile.TemporaryDirectory() as root, \
                patch.object(run, "click_client", return_value=True) as click:
            path, _ = self.run_frames(Path(root), [None, None], [offer, victory], picture=picture)
            events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
            reroll, = [e for e in events if e["kind"] == "reroll"]
            self.assertEqual((reroll["screen"], reroll["remaining"], reroll["click_sent"]),
                             ("level_up", 3, True))
            self.assertFalse(any(e["kind"] == "card" for e in events))
            click.assert_called_once_with(1, 680, 656)

    def test_chat_detection_only_for_movement_in_the_say_input(self):
        self.assertTrue(movement_in_chat((TextLine("Say: wswaw", .07, .93, 1),)))
        self.assertFalse(movement_in_chat((TextLine("Say: Hello", .07, .93, 1),)))
        self.assertFalse(movement_in_chat((TextLine("Say: wswaw", .12, .85, 1),)))

    def test_defeat_reads_result_clock_even_if_hud_has_disappeared(self):
        survived = TextLine("Survived", .479, .636, 1)
        self.assertEqual(survived_timer((survived, TextLine("06:27", .548, .636, 1))), "06:27")
        self.assertIsNone(survived_timer((survived, TextLine("60:90", .548, .636, 1))))
        self.assertIsNone(survived_timer((survived, TextLine("01:00", .548, .12, 1))))

    def test_enter_to_armory_per_zone(self):
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                self.replay(Path(root), zone)

    def test_overlapping_bars_and_lost_coordinates_cannot_skip_a_boss(self):
        for zone, schedule in ZONE_BOSSES.items():
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                minute, first = schedule[0]
                base = Reading(zone, "elite", 1, 0, 0, (14, 0), (6, 0), (0, 0), 25,
                               8, None, None, 4, None, 10)
                playing = Observation("playing", (), (), 1., f"{minute:02d}:02", True, first,
                                      gold=200, cache_cost=20)
                boss = replace(base, kind="boss", serial=2, kills=1)
                # The elite still lives when the first boss appears. Later,
                # another bar, an unrelated kill and the final boss appear
                # before the dead schedule row for the first boss.
                other = replace(boss, kind="finalBoss", serial=3, kills=2)
                second = replace(boss, serial=4, kills=2, bosses=1)
                samples = [base, base, boss, None, replace(boss, target=None),
                           other, second, replace(second, kind=None, target=None, bosses=2, kills=3)]
                frames = [replace(s, tick=i+1, position=(i, 0)) if s else None
                          for i, s in enumerate(samples)] + [None]
                wrong = replace(playing, priority_name=schedule[1][1],
                                lines=(TextLine(f"{first} is defeated!", .1, .84, 1.),))
                obs = [playing, playing, playing, wrong, wrong, wrong, wrong, playing,
                       replace(playing, state="defeat", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs)
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                focus = [(e["event"], e["serial"]) for e in events if e["kind"] == "foe_focus"]
                self.assertEqual(focus, [("engaged", 1), ("slain", 1), ("engaged", 2),
                                         ("slain", 2), ("engaged", 4), ("slain", 4)])
                sequence = [(e["event"], e.get("boss", e.get("serial"))) for e in events
                            if e["kind"] in ("foe_focus", "boss_route")
                            and e["event"] in ("engaged", "slain", "defeated")]
                self.assertLess(sequence.index(("slain", 1)), sequence.index(("engaged", first)))
                self.assertLess(sequence.index(("defeated", first)), sequence.index(("engaged", 4)))
                self.assertFalse(any(e.get("serial") == 3 for e in events if e["kind"] == "steering"))
                self.assertGreaterEqual(sum(e["kind"] == "foe_search" for e in events), 3)
                self.assertEqual(json.loads(path.read_text())["bosses_defeated"], [first, schedule[1][1]])

    def test_boss_takes_over_from_distant_guardian_without_phantom_kill(self):
        for zone, schedule in ZONE_BOSSES.items():
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                # Feralas 06:33–08:07. The guardian was already over 60 m
                # away before the second scheduled boss came into play.
                guardian = Reading(zone, "guardian", 6, 5, 1, (19, 0), (6, 0), (0, 0), 120,
                                   5, None, None, 4, None, 10)
                boss = replace(guardian, kind="boss", serial=7, target=(16, 0))
                killed = replace(boss, kind=None, target=None, kills=6, bosses=2)
                samples = (guardian, replace(guardian, target=(62, 0)), boss, boss, killed)
                frames = [replace(s, tick=i+1, position=(i, 0)) for i, s in enumerate(samples)] + [None]
                playing = Observation("playing", (), (), 1., f"{schedule[1][0]:02d}:01", True,
                                      schedule[1][1], gold=0, cache_cost=20)
                path, _ = self.run_frames(Path(root), frames, [playing]*5 + [
                    replace(playing, state="defeat", health=None)])
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([(e["event"], e["serial"]) for e in events if e["kind"] == "foe_focus"],
                                 [("engaged", 6), ("disengaged", 6), ("engaged", 7), ("slain", 7)])
                self.assertTrue(any(e["kind"] == "boss_route" and e["event"] == "engaged"
                                    and e["boss"] == schedule[1][1] for e in events))
                self.assertEqual(json.loads(path.read_text())["confirmed_focus_kills"], 6)

    def test_late_elite_lock_and_counter_restart_during_the_same_boss(self):
        for zone, schedule in ZONE_BOSSES.items():
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                minute, first = schedule[0]
                playing = Observation("playing", (), (), 1., f"{minute:02d}:01", True, first,
                                      gold=200, cache_cost=20)
                base = Reading(zone, None, 4, 4, 0, None, (6, 0), (0, 0), 25,
                               8, None, None, 4, None, 10)
                # The timer is due one frame before we receive the active
                # elite. ZoneGuide cannot aim at the boss until it dies.
                elite = replace(base, kind="elite", serial=5, target=(14, 0))
                boss = replace(elite, kind="boss", serial=6, kills=5)
                reset = replace(boss, serial=1, kills=0, totems=2, target=(0, 16))
                # Another reset with a newly cleared schedule row must
                # instead create a fresh lock for the next boss.
                active = replace(reset, serial=2, kills=1, bosses=1)
                third = replace(reset, bosses=2)
                killed = replace(third, kind=None, target=None, kills=1, bosses=3)
                frames = [replace(s, tick=i+1, position=(i, 0))
                          for i, s in enumerate((base, base, elite, boss, reset, reset, active, third, killed))] + [None]
                obs = [replace(playing, gold=0)] + [playing] * 7 + [
                    replace(playing, gold=0), replace(playing, state="defeat", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs)
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([(e["event"], e["serial"]) for e in events if e["kind"] == "foe_focus"],
                                 [(event, serial) for serial in range(5, 9) for event in ("engaged", "slain")])
                self.assertFalse(any(e["kind"] in ("foe_search", "cache_seek") for e in events))
                self.assertEqual(json.loads(path.read_text())["bosses_defeated"], [b for _, b in schedule[:3]])

    def test_missing_guide_releases_only_on_matching_live_boss_notice(self):
        for zone, schedule in ZONE_BOSSES.items():
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                minute, first = schedule[0]
                boss = Reading(zone, "boss", 7, 6, 0, (14, 0), (6, 0), (0, 0), 50,
                               8, None, None, 4, None, 11)
                playing = Observation("playing", (), (), 1., f"{minute:02d}:30", False)
                notice = TextLine(f"{first} is defeated!", .5, .34, 1)
                wrong = TextLine(f"{schedule[1][1]} is defeated!", .5, .34, 1)
                obs = [playing, replace(playing, lines=(replace(notice, x=.1, y=.86),)),
                       replace(playing, lines=(wrong,)), replace(playing, lines=(notice,)),
                       playing, playing, replace(playing, state="defeat", health=None)]
                # The dead boss's old serial may linger for several frames.
                frames = [boss, None, None, None, replace(boss, tick=25), replace(boss, tick=30), None]
                path, _ = self.run_frames(Path(root), frames, obs)
                events = [json.loads(row) for row in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([e["event"] for e in events if e["kind"] == "foe_focus"],
                                 ["engaged", "slain"])
                self.assertEqual(sum(e["kind"] == "foe_search" for e in events), 2)
                self.assertEqual(json.loads(path.read_text())["bosses_defeated"], [first])

    def test_strict_healing_then_magma_on_level_up_in_every_zone(self):
        playing = Observation("playing", (), (), 1., "05:07", False)
        heal = Card(1, "Healing Wave", "RARE", False, .28, .54)
        frost = Card(1, "Frost Shock", "LEGENDARY", True, .28, .54)
        magma = Card(2, "Magma Totem", "COMMON", False, .50, .54)
        searing = Card(3, "Searing Totem", "LEGENDARY", False, .72, .54)
        lines = (TextLine("Rank 6 » 7 +7% healing", .28, .61, 1),
                 TextLine("Rank 9 » 10 +18% damage", .50, .61, 1),
                 TextLine("Rank 2 » 3 +2 targets", .72, .61, 1),
                 TextLine("Reroll 3", .68, .82, 1))
        for zone in ZONE_BOSSES:
            base = Reading(zone, None, 0, 0, 0, None, None, (0, 0), 25,
                           8, (0, 0), .7, 4, None, 50)
            for first, picked in ((heal, heal), (frost, magma)):
                offer = Observation("level_up", lines if first == heal else lines[1:],
                                    (first, magma, searing), None, None, False)
                obs = [playing, offer, replace(playing, state="victory", health=None)]
                with self.subTest(zone=zone, first=first.name), tempfile.TemporaryDirectory() as root, \
                        patch.object(run, "click_client", return_value=True) as click:
                    self.run_frames(Path(root), [base, None, None], obs,
                                    picture=Mock(width=1000, height=800))
                    click.assert_called_once_with(1, round(1000 * picked.x), 432)

    def test_records_totem_offers_separately_from_selected_card_and_click(self):
        playing = Observation("playing", (), (), 1., "00:44", False)
        bonuses = (TextLine("+1 target", .28, .61, 1), TextLine("+2 targets", .50, .61, 1))
        area = TextLine("+12% area", .28, .63, 1)
        heal = TextLine("-6% cooldown", .72, .61, 1)
        for lines, third, selected, sent, animating in (
            (bonuses + (area,), "Frost Shock", 1, True, False),
            (bonuses, "Frost Shock", 1, False, False),
            (bonuses + (heal,), "Healing Wave", 3, True, True),
            ((area,), "Frost Shock", 1, True, False),
            ((area, heal), "Healing Wave", 3, True, True),
        ):
            cards = (Card(1, "Magma Totem", "LEGENDARY", False, .28, .54),
                     Card(2, "Searing Totem", "COMMON", False, .50, .54),
                     Card(3, third, "COMMON", False, .72, .54))
            offer = replace(playing, state="level_up", cards=cards, lines=lines, timer=None, health=None)
            observations = [offer, replace(playing, state="victory")]
            if animating:
                observations.insert(0, replace(offer, cards=(), lines=()))
            picture = Mock(width=1000, height=800)
            with self.subTest(lines=lines, sent=sent), tempfile.TemporaryDirectory() as root, \
                    patch.object(run, "click_client", return_value=sent) as click:
                path, _ = self.run_frames(Path(root), [None] * len(observations), observations,
                                          picture=picture)
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                event, = (e for e in events if e["kind"] == "card")
                click.assert_called_once_with(1, round(1000 * cards[selected - 1].x), 432)
                self.assertEqual(event["number"], selected)
                self.assertIs(event["click_sent"], sent)
                self.assertEqual(event["totem_extra_targets"], 1 if selected == 1 and bonuses[0] in lines else 0)
                self.assertEqual([c["totem_extra_targets"] for c in event["choices"]],
                                 [1, 2, 0] if bonuses[0] in lines else [0, 0, 0])
                self.assertEqual(event["totem_area_gain"], 12 if selected == 1 and area in lines else 0)
                self.assertEqual([c["totem_area_gain"] for c in event["choices"]],
                                 [12, 0, 0] if area in lines else [0, 0, 0])
                expected = r"^totem-offer-\d+\.png$" if animating else r"^state-\d+-level_up\.png$"
                self.assertRegex(event["offer_frame"], expected)
                picture.save.assert_any_call(path.parent / event["offer_frame"])

    def test_group_or_rapid_damage_interrupts_totem_turn_and_affordable_cache(self):
        playing = Observation("playing", (), (), 1., "09:43", False, gold=19, cache_cost=20)
        affordable = replace(playing, gold=20, timer="09:44")
        for zone in ZONE_BOSSES:
            for warning in ("escape_warning", "health_warning"):
                with self.subTest(zone=zone, warning=warning), tempfile.TemporaryDirectory() as root:
                    base = Reading(zone, None, 0, 0, 0, None, (8, 0), (0, 0), 0,
                                   None, None, None, 4, None, 0)
                    base = replace(base, last_totem=(0, 0), cooldown=3, totems=2)
                    observations = [playing, replace(playing, health=.94)]
                    if warning == "escape_warning":
                        banner = TextLine("A pack hunts you!", .5, .37, 1)
                        observations.append(replace(affordable, lines=(banner,)))
                        health = [.94, .94, .94, 1.]
                    else:
                        # The second hit is a fast frame that skips OCR.
                        health = [.94, .88, .88, 1.]
                    observations.extend((affordable, replace(playing, state="victory")))
                    frames = [replace(base, tick=i, position=(i, 0), last_totem=(-i, 0))
                              for i in range(4)] + [None]
                    path, _ = self.run_frames(Path(root), frames, observations, health)
                    events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                    kinds = [e["kind"] for e in events]
                    self.assertEqual(kinds.count(warning), 1)
                    self.assertNotIn("cache_seek", kinds)
                    self.assertEqual([e["action"] for e in events if e["kind"] in ("steering", "critical_retreat")],
                                     ["totem_orbit", "totem_orbit", "attack_escape", "attack_escape"])
                    if warning == "health_warning":
                        self.assertTrue(any(e.get("fast") for e in events if e["kind"] == "critical_retreat"))

    def test_close_label_then_runner_interrupts_a_cache_even_at_full_health(self):
        playing = Observation("playing", (), (), 1., "06:56", False, gold=200, cache_cost=20)
        runner = replace(playing, lines=(TextLine("Longtooth Runner", .275, .11, 1.),))
        base = Reading("Feralas", None, 0, 0, 0, None, (8, 0), (0, 0), 0,
                       None, None, None, 4, None, 0)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                # The close enemy is visible on the fast frame before OCR reads
                # the portrait. The same boss remains locked during the escape.
                locked = replace(base, kind="boss", serial=3, target=(-16., -2.))
                frames = [replace(sample, zone=zone, tick=i, position=(i, 0))
                          for i, sample in enumerate([base, base, locked, locked])] + [None]
                observations = [replace(playing, gold=0), runner, playing, replace(playing, state="victory")]
                hazards = [OrangeHazard(), OrangeHazard(melee_side="left")] + [OrangeHazard()] * 3
                path, _ = self.run_frames(Path(root), frames, observations, hazards=hazards)
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([e["side"] for e in events if e["kind"] == "melee_warning"
                                  and e["fast"]], ["left"])
                self.assertEqual([e["reason"] for e in events if e["kind"] == "escape_warning"], ["runner"])
                self.assertTrue(any(e.get("fast") and e.get("action") == "attack_escape" for e in events))
                self.assertNotIn("cache_seek", [e["kind"] for e in events])
                self.assertEqual([(e["serial"], e["action"]) for e in events if e["kind"] == "steering"
                                  and e.get("target")], [(3, "attack_escape"), (3, "attack_escape")])

    def test_hurt_after_turn_takes_clear_escape_before_reading_text_again(self):
        # Feralas 05:08-05:12. The boss is behind us so we cannot reverse
        # through it. The next frame is clear even without a new hit.
        playing = Observation("playing", (), (), 1., "05:07", True)
        obs = [playing, replace(playing, health=.23, timer="05:12"),
               replace(playing, health=None, state="defeat", timer="05:14")]
        base = Reading("Feralas", "boss", 2, 1, 0, (-8, 0), (8, 0), (0, 0), 0,
                       None, None, None, 4, None, 0)
        clear = BuildingEstimate()
        buildings = [clear, BuildingEstimate(obstacle_turn="D"), clear, clear, clear, clear]
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                frames = [replace(base, zone=zone, tick=i, position=(i, 0), target=(-d, 0))
                          for i, d in enumerate((16, 8, 15, 7, 7))] + [None]
                picture = Mock()
                path, _ = self.run_frames(Path(root), frames, obs, [.78, .78, .42, .23, None],
                                          buildings=buildings, picture=picture)
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([(e["step"], e["action"]) for e in events if e.get("fast")],
                                 [(1, "obstacle_preview"), (2, "attack_escape"), (3, "attack_escape")])
                self.assertTrue(any(e.get("health") == .23 and e["kind"] == "steering" for e in events))
                self.assertTrue(any(c.args[0].name.startswith("danger-") for c in picture.save.call_args_list))

    def test_quick_follow_up_needs_a_fresh_tick_and_visible_hud(self):
        playing = Observation("playing", (), (), 1., "05:07", True)
        base = Reading("Feralas", "boss", 2, 1, 0, (-7, 0), None, (0, 0), 0,
                       None, None, None, 4, None, 0)
        for tick, hp in ((1, .40), (2, None)):
            with self.subTest(tick=tick, hp=hp), tempfile.TemporaryDirectory() as root:
                frames = [base, replace(base, tick=1), replace(base, tick=tick)]
                obs = [playing, replace(playing, health=None, state="defeat")]
                path, _ = self.run_frames(Path(root), frames, obs, [.48, hp],
                                          hazards=[OrangeHazard(), OrangeHazard(), OrangeHazard(True)])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([e["step"] for e in events if e.get("fast")], [1])

    def test_zone_history_and_shrinking_range_trigger_fast_escape_at_full_health(self):
        playing = Observation("playing", (), (), 1., "04:20", True, gold=200, cache_cost=20)
        base = Reading(None, "boss", 2, 1, 0, (16, 0), (3, 0), (0, 0), 110,
                       9, (0, 5), .7, 65535, None, 251)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                prior = [{"zone": zone, "run": str(i), "outcome": "defeat",
                          "defeat_cause": {"attack": "Melee"}} for i in range(2)]
                (root / "bot_memory.json").write_text(json.dumps(
                    {"version": 1, "areas": {}, "runs": prior}), encoding="utf-8")
                foe = replace(base, zone=zone)
                frames = [foe, replace(foe, tick=5, position=(3, 0), target=(13, 0)),
                          replace(foe, tick=15, position=(3, 6), target=(17, 0), last_totem=(0, 7)), None]
                obs = [playing, playing, replace(playing, state="victory", health=None)]
                path, taps = self.run_frames(root, frames, obs)
                report = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(report["combat"], {"target_range_m": 14, "approach_warnings": 1,
                                                    "totem_samples": 2, "mean_distance_to_last_totem_m": 6})
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                alert, = [e for e in events if e["kind"] == "approach_warning"]
                self.assertEqual((alert["distance_m"], alert["closing_m"], alert["health"]), (13, 2.4, 1))
                self.assertEqual([e["action"] for e in events if e.get("fast")], ["attack_escape"])
                self.assertNotIn("cache_seek", [e["kind"] for e in events])
                self.assertNotIn(run.VK["ENTER"], taps)

    def test_banner_before_ocr_interrupts_loot_at_full_health_and_keeps_boss_lock(self):
        playing = Observation("playing", (), (), 1., "07:20", False, gold=200, cache_cost=20)
        swarm = (TextLine("Swarm surrounds you!", .5, .347, .99),)
        base = Reading(None, None, 0, 0, 0, None, (8, 0), (0, 0), 110,
                       9, (0, 5), .7, 65535, None, 231)
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                foe = replace(base, kind="boss", serial=9, target=(-18, 0))
                frames = [replace(s, zone=zone, tick=231+i*4, position=(i*3, 0))
                          for i, s in enumerate((base, base, foe, foe, foe))] + [None]
                obs = [replace(playing, gold=0), playing, replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [1., 1., 1., 1., None],
                                          banners=[swarm, swarm, swarm])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                self.assertEqual([e["step"] for e in events if e.get("swarm") and e.get("fast")], [1, 2, 3])
                self.assertNotIn("cache_seek", [e["kind"] for e in events])
                self.assertTrue(any(e["kind"] == "steering" and e["serial"] == 9
                                    and e.get("swarm") and e["action"] == "attack_escape" for e in events))

    def test_flanked_without_banner_then_pillar_interrupts_escape_before_next_full_read(self):
        playing = Observation("playing", (), (), 1., "04:45", False, gold=200, cache_cost=20)
        clear, outside = OrangeHazard(), BuildingEstimate()
        flank = OrangeHazard(melee_side="both")
        pillar = BuildingEstimate(wall_side="right", obstacle_turn="A")
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                foe = Reading(zone, "boss", 4, 0, 0, (-17, 0), (6, 0), (0, 0), 110,
                              9, (0, 5), .7, 65535, None, 1)
                frames = [replace(foe, tick=1+i*4, position=(x, 0))
                          for i, x in enumerate((0, 3, 6, 6, 9))] + [None]
                obs = [playing, playing, replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [1., 1., 1., 1., None],
                                          hazards=[clear, flank, clear, clear, clear, clear],
                                          buildings=[outside, outside, pillar, outside, outside, outside])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e for e in events if e.get("swarm") and e.get("fast")]
                self.assertEqual([e["action"] for e in moves],
                                 ["attack_escape", "obstacle_preview", "attack_escape"])
                self.assertEqual(moves[0]["turn"], 0)
                self.assertEqual((moves[1]["wall_side"], moves[1]["obstacle_turn"]), ("right", "A"))
                self.assertFalse(any(e["kind"] == "cache_seek" for e in events))

    def test_repeated_trunk_turns_at_same_spot_never_record_a_phantom_boundary(self):
        playing = Observation("playing", (), (), 1., "05:12", False)
        tree = BuildingEstimate(obstacle_turn="A", wall_side="right")
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, None, 0, 0, 0, None, None, (5.5, -33.5), 110,
                               9, (0, 5), .7, 65535, None, 7)
                frames = [replace(base, tick=7+i*10) for i in range(4)] + [None]
                obs = [playing]*4 + [replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [1., 1., 1., None],
                                          buildings=[tree]*4 + [BuildingEstimate()])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e["action"] for e in events if e["kind"] == "obstacle_recovery"]
                self.assertEqual(moves, ["obstacle_preview", "obstacle_preview",
                                         "obstacle_clearance", "obstacle_reorient"])
                self.assertEqual([e.get("reason") for e in events if e["kind"] == "obstacle_stall"], ["turns"])
                self.assertFalse(any(e["kind"] == "navigation_mark" for e in events))

    def test_approaching_pack_and_blocked_lane_turn_then_resume_across_all_zones(self):
        playing = Observation("playing", (), (), 1., "04:18", False, gold=200, cache_cost=20)
        alert = (TextLine("Gordunni Brute approaches!", .5, .347, .97),)
        clear = BuildingEstimate()
        for zone in ZONE_BOSSES:
            for kind, side, turn in (("tree", "left", "D"), ("crate", "right", "A")):
                with self.subTest(zone=zone, kind=kind), tempfile.TemporaryDirectory() as root:
                    base = Reading(zone, "boss", 2, 1, 0, (-13, 0), (7, 0), (0, 0), 110,
                                   9, (0, 5), .7, 65535, None, 1)
                    frames = [replace(base, tick=1+i*5, position=(x, 0))
                              for i, x in enumerate((0, 3, 3, 7))] + [None]
                    blocked = BuildingEstimate(obstacle_turn=turn, wall_side=side, scenery=kind)
                    obs = [playing, playing, replace(playing, state="victory", health=None)]
                    path, _ = self.run_frames(Path(root), frames, obs, [1., 1., 1., None],
                                              banners=[alert, (), ()],
                                              buildings=[clear, blocked, clear, clear, clear])
                    events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                    moves = [e for e in events if e.get("fast") and e.get("swarm")]
                    self.assertEqual([e["action"] for e in moves], ["obstacle_preview", "attack_escape"])
                    self.assertEqual((moves[0]["obstacle_turn"], moves[0]["scenery"]), (turn, kind))
                    self.assertTrue(any(e.get("fast") and e.get("reason") == "reinforcements" for e in events))
                    self.assertFalse(any(e["kind"] in ("cache_seek", "obstacle_stall") for e in events))

    def test_pinned_in_a_pack_reorient_after_two_turns_and_move_on_first_clear_frame(self):
        playing = Observation("playing", (), (), 1., "06:20", False)
        banner = (TextLine("Gordunni Brute approaches!", .5, .347, .99),)
        wall = BuildingEstimate(obstacle_turn="A", wall_side="right")
        clear = BuildingEstimate()
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone), tempfile.TemporaryDirectory() as root:
                base = Reading(zone, "guardian", 5, 0, 1, (48.25, -57.5), (2, 0), (0, 0), 191,
                               9, (0, 0), .7, 65535, None, 233)
                frames = [replace(base, tick=t, position=(x, 0))
                          for t, x in ((233, 0), (243, 3), (250, 3), (2, 3), (8, 3))] + [None]
                obs = [playing, replace(playing, state="victory", health=None)]
                path, _ = self.run_frames(Path(root), frames, obs, [.77, .55, .4, .45, None],
                                          banners=[banner, (), ()],
                                          buildings=[clear, wall, wall, wall, clear, clear])
                events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
                moves = [e for e in events if e.get("action") and e.get("fast")]
                self.assertEqual([e["action"] for e in moves], ["obstacle_preview", "obstacle_preview",
                                                               "obstacle_reorient", "attack_escape"])
                self.assertEqual([e.get("reason") for e in events if e["kind"] == "obstacle_stall"], ["turns"])
                self.assertFalse(any(e["kind"] in ("navigation_mark", "cache_seek") for e in events))

    def test_one_cache_while_replacement_prompt_flickers_until_play_resumes(self):
        playing = Observation("playing", (), (), 1., "06:05", False, gold=640, cache_cost=86)
        treasure = replace(playing, state="treasure", timer=None, health=None,
                           lines=(TextLine("Battleground Cache", .5, .28, 1),))
        unreadable = replace(playing, timer=None, health=None, gold=None, cache_cost=None)
        observations = [playing, treasure, unreadable, treasure, unreadable, treasure,
                        replace(playing, timer="07:51", gold=1106, cache_cost=116),
                        treasure, replace(playing, state="victory")]
        base = Reading("Feralas", None, 0, 0, 0, None, (6, 0), (0, 0), 0,
                       None, None, None, 4, None, 0)
        frames = [base, None, None, None, None, None, replace(base, tick=10), None, None]
        with tempfile.TemporaryDirectory() as root:
            path, _ = self.run_frames(Path(root), frames, observations)
            events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
            self.assertEqual([e["cost_before"] for e in events if e["kind"] == "cache_opened"], [86, 116])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["cache_opened"], 2)

    def test_feralas_amulet_buttons_with_fused_shortcuts_still_require_the_exact_offer(self):
        lines = tuple(TextLine(text, x, y, .94) for text, x, y in (
            ("AMULET", .498, .302), ("WORN NOW", .384, .446), ("NEW", .616, .447),
            ("Medallion of Steadfast", .384, .545), ("Might", .383, .569),
            ("The Eye of Hakkar", .616, .546), ("+5% critical strike", .616, .583),
            ("Cancel Esc", .436, .757), ("Confirm Enter", .547, .757)))
        swap = amulet_swap(lines)
        eye = Card(3, "The Eye of Hakkar", "RARE", False, .72, .54)
        self.assertEqual(swap.button(eye, lines), lines[-1])
        self.assertIsNone(swap.button(replace(eye, name="Other Ring"), lines))
        self.assertIsNone(amulet_swap(lines[:-1] + (replace(lines[-1], text="Confirm sale"),)))

    def test_confirm_only_the_matching_amulet_once_and_keep_an_equipped_favourite(self):
        cards = (Card(1, "Band of Accuria", "UNCOMMON", False, .28, .54),
                 Card(2, "Another Ring", "COMMON", False, .50, .54),
                 Card(3, "Amulet of the", "UNCOMMON", False, .72, .54))
        treasure = Observation("treasure", (TextLine("Battleground Cache", .5, .28, 1),
                                            TextLine("-12% cooldowns", .72, .62, 1)),
                               cards, None, None, False)
        victory = replace(treasure, state="victory", cards=(), lines=())
        for worn, offered, expect in (("Animated Chain", "Amulet of the Darkmoon", True),
                                      ("Amulet of the Ancients", "Amulet of the Darkmoon", False),
                                      ("Animated Chain", "The Eye of Hakkar", None)):
            lines = tuple(TextLine(text, x, y, 1.) for text, x, y in (
                ("AMULET", .5, .32), ("WORN NOW", .38, .47), ("NEW", .62, .47),
                (worn, .38, .56), ("+25% max health", .38, .63),
                (offered, .62, .56), ("-12% cooldowns", .62, .61),
                ("Cancel", .42, .736), ("Confirm", .55, .736)))
            self.assertIsNone(amulet_swap(lines[:-1]))
            swap = amulet_swap(lines)
            self.assertIsNotNone(swap)
            prompt = replace(treasure, state="amulet_swap", lines=lines, cards=(), swap=swap)
            clock = [100.]

            def screens():
                yield prompt  # never accept a dialog opened by the player
                yield treasure
                clock[0] += 1
                yield prompt
                clock[0] += 1
                yield prompt
                if expect is False:
                    yield treasure
                yield victory

            with self.subTest(worn=worn, offered=offered), tempfile.TemporaryDirectory() as root, \
                    patch.object(run.time, "monotonic", lambda: clock[0]), \
                    patch.object(run, "click_client", return_value=True) as click:
                path, taps = self.run_frames(Path(root), [None]*6, screens(),
                                             picture=Mock(width=1000, height=800))
                self.assertNotIn(run.VK["ENTER"], taps)
                expected = [720] if expect is None else [720, 550] if expect else [720, 420, 280]
                self.assertEqual([c.args[1] for c in click.call_args_list], expected)
                self.assertEqual(json.loads(path.read_text())["cache_opened"], 1)

    def replay(self, root, zone):
        base = Reading(zone, None, 0, 0, 0, None, (10, 0), (0, 0), 0,
                       None, None, None, 4, None, 0)
        elite = replace(base, kind="elite", target=(3, 0), serial=1)
        playing = Observation("playing", (), (), 1, "00:02", False, gold=20, cache_cost=20)
        samples = [base, base, base, base, elite, None, replace(elite, target=(12, 0))]
        chat = replace(playing, lines=(TextLine("Say: wswaw", .07, .93, 1),))
        observations = [replace(playing, state="ready"), chat, chat, replace(playing, gold=19),
                        playing, playing, playing]
        for i in range(1, 6):
            samples.append(replace(base, kind="boss" if i < 5 else "finalBoss", target=(12, 0),
                                   serial=i+1, kills=i, bosses=i-1))
            observations.append(playing)
            samples.append(replace(base, serial=i+1, kills=i+1, bosses=i, totems=i*20, last_gap=5))
            observations.append(playing)
            if i == 1:
                samples.append(None)
                observations.append(replace(playing, state="treasure",
                                            lines=(TextLine("Battleground Cache", .5, .28, 1),)))
        observations.append(replace(playing, state="victory"))
        samples.append(None)
        frames = [replace(s, tick=i, position=(i, 0)) if s else None
                  for i, s in enumerate(samples)]
        path, taps = self.run_frames(root, frames, observations)
        self.assertEqual(taps.count(run.VK["ESCAPE"]), 1)
        self.assertNotIn(run.VK["ENTER"], taps)
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["zone"], zone)
        self.assertEqual(report["bosses_defeated"], [boss for _, boss in ZONE_BOSSES[zone]])
        self.assertEqual(report["bosses_confirmed_in_order"], 5)
        self.assertEqual(report["confirmed_focus_kills"], 6)
        self.assertEqual(report["cache_opened"], 1)
        self.assertEqual(report["totems"]["estimated"], 100)
        self.assertEqual(report["outcome"], "victory")
        events = [json.loads(line) for line in path.with_name("events.jsonl").read_text().splitlines()]
        seeks = [e for e in events if e["kind"] == "cache_seek"]
        self.assertTrue(seeks)
        self.assertTrue(all(e["gold"] == 20 for e in seeks))
        self.assertIn("foe_search", [e["kind"] for e in events])
        self.assertEqual([e["serial"] for e in events if e["kind"] == "foe_focus"
                          and e["event"] == "engaged"], [1, 2, 3, 4, 5, 6])
        self.assertEqual([(e["event"], e["boss"]) for e in events if e["kind"] == "boss_route"
                          and e["event"] in ("engaged", "defeated")],
                         [(kind, name) for _, name in ZONE_BOSSES[zone] for kind in ("engaged", "defeated")])

    def run_frames(self, root, frames, observations, health=None, *, picture=None, hazards=None,
                   buildings=None, banners=None):
        keyboard, vision, equipment = MagicMock(), Mock(), Mock()
        if picture is None:
            picture = Mock()
        keyboard.__enter__.return_value.stop_requested.return_value = False
        vision.observe.side_effect = observations
        vision.alert_lines.return_value = ()
        vision.alert_lines.side_effect = banners
        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(sys, "argv", ["bot.run", "--artifacts", str(root / "runs")]))
            stack.enter_context(patch.object(run.mss, "MSS", MagicMock()))
            stack.enter_context(patch.object(run.time, "sleep"))
            stack.enter_context(patch.object(Movement, "_wait", return_value=None))
            stack.enter_context(patch.multiple(
                run, enable_dpi_awareness=Mock(), activate_game_window=Mock(),
                game_is_foreground=Mock(return_value=True), find_game_window=Mock(return_value=1),
                GameKeyboard=Mock(return_value=keyboard), Vision=Mock(return_value=vision),
                capture_client=Mock(return_value=picture), decode=Mock(side_effect=frames),
                detect_water=Mock(return_value=WaterEstimate(False, 0, 0, 0, 0)),
                detect_orange_hazard=Mock(return_value=OrangeHazard(), side_effect=hazards),
                detect_building=Mock(return_value=BuildingEstimate(), side_effect=buildings),
                hud_health_fraction=Mock(return_value=1, side_effect=health), map_heading=Mock(return_value=(1, 0)),
                map_texture=Mock(return_value=None), bank_turn=Mock(return_value=None),
                equip_after_run=equipment))
            run.main()
        equipment.assert_called_once()
        taps = [call.args[0] for call in keyboard.__enter__.return_value.tap.call_args_list]
        return next(root.glob("runs/*/summary.json")), taps
