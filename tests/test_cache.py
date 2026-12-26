"""Read the wallet and the current cache price from the combat HUD."""

import unittest
from unittest.mock import Mock, patch

from bot.bosses import ZONE_BOSSES
from bot.keyboard import VK
from bot.minimap import CacheBearing, CacheBudget
from bot.movement import Movement
from bot.terrain import WaterEstimate
from bot.vision import TextLine, hud_cache_budget


class CacheBudgetTests(unittest.TestCase):
    def test_reads_combined_and_split_hud_labels(self):
        combined = (TextLine("Gold 308 cache 31", .786, .094, 1),)
        split = (TextLine("Gold 381", .758, .094, 1),
                 TextLine("cache 45", .819, .094, 1))
        self.assertEqual(hud_cache_budget(combined), (308, 31))
        self.assertEqual(hud_cache_budget(split), (381, 45))

    def test_treats_exact_price_as_affordable_and_skips_unreadable_hud(self):
        equal = (TextLine("Gold 20 cache 20", .79, .094, 1),)
        missing = (TextLine("Kicd c C c0", .77, .094, .4),)
        gold, cost = hud_cache_budget(equal)
        self.assertGreaterEqual(gold, cost)
        self.assertEqual(hud_cache_budget(missing), (None, None))

    def test_ignores_results_totals_outside_hud(self):
        results = (TextLine("Gold earned 2,284", .5, .82, 1),
                   TextLine("Caches opened 8", .5, .9, 1))
        self.assertEqual(hud_cache_budget(results), (None, None))

    def test_gold_and_cache_price_have_the_same_rule_in_all_zones(self):
        for zone in ZONE_BOSSES:
            with self.subTest(zone=zone):
                budget = CacheBudget()
                budget.observe(205, 206, 1)
                self.assertFalse(budget.affordable(1))
                budget.observe(206, 206, 2)
                self.assertTrue(budget.affordable(2))
                budget.observe(1839, 206, 3)
                self.assertTrue(budget.affordable(3))

    def test_budget_survives_brief_ocr_loss_but_not_a_cache_purchase(self):
        budget = CacheBudget()
        budget.observe(1839, 206, 10)
        budget.observe(None, None, 12)
        self.assertTrue(budget.affordable(24))
        self.assertFalse(budget.affordable(26))
        budget.observe(1839, 206, 27)
        budget.invalidate()
        self.assertFalse(budget.affordable(28))


class CacheNavigationTests(unittest.TestCase):
    def test_walks_to_distant_cache_and_slows_down_near_chest(self):
        movement = Movement(42)
        keyboard = Mock()
        held = set()
        keyboard.hold.side_effect = held.add
        keyboard.release.side_effect = held.discard
        keyboard.release_all.side_effect = held.clear
        dry = WaterEstimate(False, 0, 0, 0, 0)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry,
                                           CacheBearing(46, 45, 3)), "cache_seek")
            self.assertEqual(held, {VK["W"]})
            self.assertEqual(movement.step(keyboard, False, dry,
                                           CacheBearing(20, 19, 2)), "cache_seek")
            self.assertEqual(held, set())

    def test_nearby_feralas_cache_gets_small_alignment_turns(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        with patch.object(movement, "_wait", return_value=None), patch.object(
                movement, "_pulse", wraps=movement._pulse) as pulse:
            for bearing in (CacheBearing(18.4, 9.5, 15.7),
                            CacheBearing(18.4, 15.3, 10.1),
                            CacheBearing(46.1, -48.4, 4.8)):
                self.assertEqual(movement.step(keyboard, False, dry, bearing), "cache_seek")
                self.assertEqual(movement.last_cache_key, "D")
                self.assertLessEqual(pulse.call_args.args[2], .34)
                keyboard.hold.assert_any_call(VK["D"])
            # Bearing measured from the skipped Feralas chest at 12:22.
            self.assertEqual(movement.step(keyboard, False, dry,
                                           CacheBearing(45.9, .6, -45.9)), "cache_seek")
            self.assertEqual(movement.last_cache_key, "A")
            self.assertLessEqual(pulse.call_args.args[2], .34)

    def test_level_up_menu_does_not_make_a_nearby_cache_look_stuck(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        cache = CacheBearing(18, 5, -17)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_seek")
            movement.cache_progress_at -= 10
            movement.interrupt_cache_seek()
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_seek")

    def test_close_cache_gets_two_short_detours_before_being_skipped(self):
        movement = Movement(42)
        keyboard = Mock()
        dry = WaterEstimate(False, 0, 0, 0, 0)
        cache = CacheBearing(17, 15, 8)
        with patch.object(movement, "_wait", return_value=None):
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_seek")
            movement.cache_progress_at -= 7
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_detour")
            keyboard.hold.assert_any_call(VK["D"])
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_seek")
            movement.cache_progress_at -= 7
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_detour")
            keyboard.hold.assert_any_call(VK["A"])
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_seek")
            movement.cache_progress_at -= 7
            self.assertEqual(movement.step(keyboard, False, dry, cache), "cache_stuck")
            self.assertGreater(movement.avoid_cache_until, movement.cache_progress_at)


if __name__ == "__main__":
    unittest.main()
