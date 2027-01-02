"""Boss order, kill confirmation, and the movement used while searching."""

import unittest
from unittest.mock import Mock, patch

from bot.bosses import BossRoute, ZONE_BOSSES
from bot.buildings import BuildingEstimate
from bot.hazards import OrangeHazard
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.vision import TextLine


def line(text: str, x: float = .5, y: float = .34) -> TextLine:
    return TextLine(text, x, y, 1)


class BossRouteTests(unittest.TestCase):
    def test_all_thirteen_zones_have_four_item_bosses_and_a_final(self):
        self.assertEqual(len(ZONE_BOSSES), 13)
        for schedule in ZONE_BOSSES.values():
            self.assertEqual(len(schedule), 5)
            self.assertEqual(tuple(sorted(t for t, _ in schedule)), tuple(t for t, _ in schedule))

    def test_ready_screen_identifies_zone_and_clock_activates_first_boss(self):
        route = BossRoute()
        events = route.update(lines=(line("Arethixm enters Arathi Basin. Move to begin.", .17, .87),),
                              seconds=0, bar_visible=False, bar_name=None)
        self.assertEqual(route.zone, "Arathi Basin")
        self.assertEqual([(event.kind, event.boss) for event in events], [("zone", "Kovork")])
        self.assertFalse(route.due)
        self.assertEqual(route.update(lines=(), seconds=239, bar_visible=False, bar_name=None), ())
        self.assertFalse(route.due)
        events = route.update(lines=(), seconds=240, bar_visible=True, bar_name="Kovork")
        self.assertEqual([event.kind for event in events], ["due", "engaged"])
        self.assertTrue(route.due)
        self.assertTrue(route.visible(True, "Kovork"))

    def test_wrong_elite_and_missing_bar_do_not_skip_the_boss(self):
        route = BossRoute(zone="Arathi Basin")
        route.update(lines=(), seconds=240, bar_visible=True, bar_name="Kovork")
        for second in (245, 255, 420, 470):
            route.update(lines=(line("Rumbling Exile is slain!"),), seconds=second,
                         bar_visible=True, bar_name="Rumbling Exile")
            self.assertEqual(route.current, "Kovork")
            self.assertTrue(route.due)
            self.assertFalse(route.visible(True, "Rumbling Exile"))

    def test_central_defeat_notice_advances_to_next_timed_boss(self):
        route = BossRoute(zone="Arathi Basin")
        route.update(lines=(), seconds=240, bar_visible=True, bar_name="Kovork")
        events = route.update(lines=(line("Kovork is defeated!"),), seconds=254,
                              bar_visible=True, bar_name="Rumbling Exile")
        self.assertEqual([(event.kind, event.boss, event.number) for event in events],
                         [("defeated", "Kovork", 1)])
        self.assertEqual(route.current, "Nimar the Slayer")
        self.assertFalse(route.due)
        events = route.update(lines=(), seconds=420, bar_visible=True, bar_name="Nimar the Slayer")
        self.assertEqual([event.kind for event in events], ["due", "engaged"])

    def test_old_chat_cannot_skip_a_boss_before_engagement(self):
        route = BossRoute(zone="Arathi Basin")
        old_chat = line("Kovork is defeated!", .1, .86)
        events = route.update(lines=(old_chat,), seconds=240,
                              bar_visible=False, bar_name=None)
        self.assertEqual([(event.kind, event.boss) for event in events],
                         [("due", "Kovork")])
        self.assertEqual(route.target, "Kovork")
        self.assertTrue(route.due)

    def test_old_notice_does_not_unlock_during_an_engagement_or_bar_loss(self):
        for zone, schedule in ZONE_BOSSES.items():
            minute, boss = schedule[0]
            old = (line(f"{boss} is defeated!", .14, .86),)
            route = BossRoute(zone=zone)
            with self.subTest(zone=zone):
                for step, visible in enumerate((True, True, False, False)):
                    route.update(lines=old, seconds=minute*60+step,
                                 bar_visible=visible, bar_name=boss if visible else None)
                    self.assertEqual(route.target, boss)
                route.update(lines=(), seconds=minute*60+5, bar_visible=False, bar_name=None)
                route.update(lines=old, seconds=minute*60+6, bar_visible=False, bar_name=None)
                self.assertEqual(route.current, schedule[1][1])

    def test_visible_boss_waits_while_the_elite_is_still_being_fought(self):
        route = BossRoute(zone="Feralas", next_index=1)
        name = route.current
        due = route.update(lines=(), seconds=422, bar_visible=True, bar_name=name, busy=True)
        self.assertEqual([e.kind for e in due], ["due"])
        self.assertFalse(route.seen)
        events = route.update(lines=(), seconds=423, bar_visible=True, bar_name=name)
        self.assertEqual([e.kind for e in events], ["engaged"])

    def test_centre_defeat_is_processed_before_another_boss_nameplate(self):
        route = BossRoute(zone="Arathi Basin")
        route.update(lines=(line("Kovork is defeated!"),), seconds=255,
                     bar_visible=False, bar_name=None)
        events = route.update(lines=(line("Nimar the Slayer is defeated!"),),
                              seconds=435, bar_visible=True, bar_name="Kovork")
        self.assertEqual([(event.kind, event.boss) for event in events],
                         [("defeated", "Nimar the Slayer")])
        self.assertEqual(route.current, "Marez Cowl")
        self.assertIsNone(route.repeat_index)

    def test_reads_crowded_centre_notice_from_recorded_nimar_frame(self):
        route = BossRoute(zone="Arathi Basin", next_index=1)
        route.update(lines=(), seconds=420, bar_visible=True, bar_name="Nimar the Slayer")
        events = route.update(lines=(line("NimargtheeSlayertisadefeated!."),),
                              seconds=437, bar_visible=False, bar_name=None)
        self.assertEqual([(event.kind, event.boss) for event in events],
                         [("defeated", "Nimar the Slayer")])
        self.assertEqual(route.current, "Marez Cowl")

    def test_confirms_kovork_from_death_cry_and_loot_when_popup_is_hidden(self):
        route = BossRoute(zone="Arathi Basin")
        route.update(lines=(), seconds=240, bar_visible=True, bar_name="Kovork")
        cry = line("Kovork yells: Impossible.", .09, .87)
        loot = line("You receive loot: Earthfury Helm] (already collected) +1.5 marks", .18, .89)
        self.assertEqual(route.update(lines=(cry,), seconds=258,
                                      bar_visible=True, bar_name="Rumbling Exile"), ())
        self.assertEqual(route.update(lines=(loot,), seconds=259,
                                      bar_visible=True, bar_name="Rumbling Exile"), ())
        events = route.update(lines=(cry, loot), seconds=260,
                              bar_visible=True, bar_name="Rumbling Exile")
        self.assertEqual([(event.kind, event.boss) for event in events],
                         [("defeated", "Kovork")])
        no_gear = BossRoute(zone="Arathi Basin")
        no_gear.update(lines=(), seconds=240, bar_visible=True, bar_name="Kovork")
        marks = line("You earn 1.5 marks (112 in all).", .1, .9)
        events = no_gear.update(lines=(cry, marks), seconds=260,
                                bar_visible=False, bar_name=None)
        self.assertEqual([event.kind for event in events], ["defeated"])

    def test_four_boss_kills_then_final_boss_for_victory(self):
        route = BossRoute(zone="Arathi Basin")
        for number, (minute, boss) in enumerate(ZONE_BOSSES["Arathi Basin"], 1):
            route.update(lines=(), seconds=minute * 60, bar_visible=True, bar_name=boss)
            events = route.update(lines=(line(f"{boss} is defeated!"),),
                                  seconds=minute * 60 + 10,
                                  bar_visible=False, bar_name=None)
            self.assertEqual([(event.kind, event.number) for event in events], [("defeated", number)])
        self.assertIsNone(route.current)
        self.assertFalse(route.due)

    def test_can_identify_zone_when_attaching_to_an_active_run(self):
        route = BossRoute()
        events = route.update(lines=(), seconds=480, bar_visible=True,
                              bar_name="Ras Frostwhisper")
        self.assertEqual(route.zone, "Scholomance")
        self.assertEqual(route.current, "Ras Frostwhisper")
        self.assertEqual([event.kind for event in events], ["zone", "due", "engaged"])

    def test_returning_boss_is_defeated_again_before_resuming_schedule(self):
        route = BossRoute(zone="Arathi Basin")
        route.update(lines=(line("Kovork is defeated!"),), seconds=255,
                     bar_visible=False, bar_name=None)
        route.update(lines=(line("Nimar the Slayer is defeated!"),), seconds=435,
                     bar_visible=False, bar_name=None)
        self.assertEqual(route.current, "Marez Cowl")
        old_chat = line("Kovork is defeated!", .1, .84)
        events = route.update(lines=(old_chat,), seconds=500,
                              bar_visible=True, bar_name="Kovork")
        self.assertEqual([event.kind for event in events], ["returned"])
        self.assertEqual(route.target, "Kovork")
        self.assertTrue(route.due)
        self.assertEqual(route.update(lines=(old_chat,), seconds=505,
                                      bar_visible=False, bar_name=None), ())
        self.assertEqual(route.target, "Kovork")
        events = route.update(lines=(old_chat, line("Kovork is defeated!")),
                              seconds=510, bar_visible=False, bar_name=None)
        self.assertEqual([event.kind for event in events], ["defeated_again"])
        self.assertEqual(route.current, "Marez Cowl")
        self.assertEqual(route.next_index, 2)
        self.assertFalse(route.due)

    def test_engaged_boss_stays_target_before_a_return_in_every_zone(self):
        for zone, schedule in ZONE_BOSSES.items():
            with self.subTest(zone=zone):
                route = BossRoute(zone=zone)
                first_minute, first = schedule[0]
                second_minute, second = schedule[1]
                route.update(lines=(), seconds=first_minute * 60,
                             bar_visible=True, bar_name=first)
                route.update(lines=(line(f"{first} is defeated!"),),
                             seconds=first_minute * 60 + 10,
                             bar_visible=False, bar_name=None)
                route.update(lines=(), seconds=second_minute * 60,
                             bar_visible=True, bar_name=second)
                events = route.update(lines=(), seconds=second_minute * 60 + 25,
                                      bar_visible=True, bar_name=first)
                self.assertEqual(events, ())
                self.assertEqual(route.target, second)
                self.assertTrue(route.due)
                self.assertFalse(route.visible(True, first))
                self.assertTrue(route.visible(True, second))
                events = route.update(lines=(line(f"{second} is defeated!"),),
                                      seconds=second_minute * 60 + 30,
                                      bar_visible=True, bar_name=first)
                self.assertEqual([(event.kind, event.boss) for event in events],
                                 [("defeated", second)])
                self.assertEqual(route.next_index, 2)
                events = route.update(lines=(), seconds=second_minute * 60 + 31,
                                      bar_visible=True, bar_name=first)
                self.assertEqual([(event.kind, event.boss) for event in events],
                                 [("returned", first)])


class BossMovementTests(unittest.TestCase):
    def test_searches_near_boss_without_following_a_cache(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        cache = CacheBearing(30, 30, 0)
        with patch.object(movement, "_wait", return_value=None):
            held_keys = []
            for _ in range(8):
                keyboard.reset_mock()
                self.assertEqual(movement.step(keyboard, False, dry, cache,
                                               boss_due=True, boss_visible=False), "boss_search")
                held_keys.append([entry.args[0] for entry in keyboard.hold.call_args_list])
            self.assertEqual(held_keys, [[VK["W"]]] * 3 + [[VK["W"], VK["D"]]]
                             + [[VK["W"]]] * 3 + [[VK["W"], VK["A"]]])
            self.assertEqual(movement.step(keyboard, False, dry, cache,
                                           focus_enemy=True, boss_due=True, boss_visible=True), "foe_orbit")

    def test_building_escape_still_overrides_boss_search(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, None,
                                           BuildingEstimate(turn_away="A"),
                                           boss_due=True), "building_avoidance")

    def test_keeps_forward_pressed_during_boss_fight_until_ground_warning(self):
        movement = Movement(42)
        keyboard = Mock()
        held = set()
        keyboard.hold.side_effect = held.add
        keyboard.release.side_effect = held.discard
        keyboard.release_all.side_effect = held.clear
        dry = WaterEstimate(False, 0, 0, 0, 0)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, None,
                                           boss_due=True, boss_visible=True,
                                           focus_enemy=True), "foe_orbit")
            self.assertEqual(held, {VK["W"]})
            self.assertEqual(movement.step(keyboard, False, dry, None,
                                           boss_due=True, boss_visible=True,
                                           focus_enemy=True), "foe_orbit")
            self.assertEqual(held, {VK["W"]})
            warning = OrangeHazard(True, underfoot=.5, ring=True)
            self.assertEqual(movement.step(keyboard, False, dry, None,
                                           boss_due=True, boss_visible=True,
                                           focus_enemy=True, orange=warning), "orange_retrace")
            self.assertEqual(held, set())
            keyboard.hold.assert_any_call(VK["S"])
