"""Keep one visible priority foe without overriding terrain recovery."""

import unittest
from unittest.mock import Mock, patch

from bot.buildings import BuildingEstimate
from bot.focus import FoeFocus
from bot.keyboard import VK
from bot.minimap import CacheBearing
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.vision import TextLine, priority_foe_name


class FoeFocusTests(unittest.TestCase):
    def test_one_foe_stays_selected_even_after_its_bar_has_been_missing(self):
        focus = FoeFocus()
        self.assertEqual(focus.update(visible=True, name="Rumbling Exile", messages=(), now=0), "engaged")
        self.assertIsNone(focus.update(visible=False, name=None, messages=(), now=2))
        self.assertIsNone(focus.update(visible=True, name="Witherbark Headhunter", messages=(), now=3))
        self.assertEqual(focus.name, "Rumbling Exile")
        self.assertEqual(focus.update(visible=True, name="Witherbark Headhunter", messages=(), now=7), "searching")
        self.assertEqual(focus.name, "Rumbling Exile")
        self.assertEqual(focus.update(visible=True, name="Witherbark Headhunter",
                                      messages=("Rumbling Exile is defeated!",), now=8), "slain")
        self.assertFalse(focus.active)

    def test_slain_notice_releases_foe_but_stale_notice_does_not(self):
        focus = FoeFocus()
        slain = ("Rumbling Exile is slain! Its lair yields treasure",)
        self.assertEqual(focus.update(visible=True, name="Rumbling Exile", messages=slain, now=0), "engaged")
        self.assertIsNone(focus.update(visible=False, name=None, messages=slain, now=1))
        self.assertTrue(focus.active)
        self.assertIsNone(focus.update(visible=True, name="Rumbling Exile", messages=(), now=2))
        self.assertEqual(focus.update(visible=False, name=None, messages=slain, now=3), "slain")
        self.assertFalse(focus.active)

    def test_missing_bar_starts_search_until_reacquired(self):
        focus = FoeFocus()
        focus.update(visible=True, name="Rumbling Exile", messages=(), now=0)
        self.assertEqual(focus.update(visible=False, name=None, messages=(), now=7), "searching")
        self.assertIsNone(focus.update(visible=False, name=None, messages=(), now=29))
        self.assertEqual(focus.update(visible=True, name="Rumbling Exile", messages=(), now=30), "reacquired")
        self.assertTrue(focus.active)

    def test_finishes_current_elite_then_leaves_next_one_for_a_cache(self):
        focus = FoeFocus()
        self.assertEqual(focus.update(visible=True, name="Gordunni Brute", messages=(),
                                      now=0), "engaged")
        self.assertIsNone(focus.update(visible=True, name="Gordunni Brute", messages=(),
                                       now=2, allow_new=False))
        self.assertTrue(focus.active)
        self.assertEqual(focus.update(visible=False, name=None,
                                      messages=("Gordunni Brute is slain!",),
                                      now=3, allow_new=False), "slain")
        self.assertIsNone(focus.update(visible=True, name="Warpwood Treant", messages=(),
                                       now=4, allow_new=False))
        self.assertFalse(focus.active)
        self.assertEqual(focus.update(visible=True, name="Warpwood Treant", messages=(),
                                      now=5, allow_new=True), "engaged")

    def test_affordable_cache_does_not_break_a_named_lock(self):
        focus = FoeFocus()
        focus.update(visible=True, name="Gordunni Brute", messages=(), now=0)
        self.assertIsNone(focus.update(visible=True, name="Warpwood Treant", messages=(),
                                       now=3, allow_new=False))
        self.assertEqual(focus.update(visible=True, name="Warpwood Treant", messages=(),
                                      now=7, allow_new=False), "searching")
        self.assertEqual(focus.name, "Gordunni Brute")

    def test_name_comes_from_health_bar_not_chat_or_timer(self):
        lines = (TextLine("07:49", .5, .10, 1),
                 TextLine("next boss in 03:10", .5, .13, 1),
                 TextLine("Rumbling Exile", .5, .153, .98),
                 TextLine("Rumbling Exile is slain!", .1, .84, 1))
        self.assertEqual(priority_foe_name(lines), "Rumbling Exile")


class FoeMovementTests(unittest.TestCase):
    def test_orbits_one_foe_before_resuming_cache_route(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        cache = CacheBearing(30, 30, 0)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, cache, focus_enemy=True), "foe_orbit")
            keyboard.hold.assert_called_with(VK["D"])
            self.assertEqual(movement.step(keyboard, False, dry, cache, focus_enemy=True), "foe_orbit")
            keyboard.hold.assert_called_with(VK["W"])
            self.assertEqual(movement.step(keyboard, False, dry, cache, focus_enemy=False), "cache_seek")

    def test_water_and_building_override_foe_orbit(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        water = WaterEstimate(True, .8, .9, .2, .4)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, None,
                                           BuildingEstimate(turn_away="A"), focus_enemy=True),
                             "building_avoidance")
            self.assertEqual(movement.step(keyboard, False, water, None, focus_enemy=True),
                             "water_avoidance")
