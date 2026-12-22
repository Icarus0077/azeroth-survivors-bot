"""Read the wallet and the current cache price from the combat HUD."""

import unittest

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


if __name__ == "__main__":
    unittest.main()
