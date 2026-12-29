"""Limited menu rerolls preserve requested spells, jewelry, and safe upgrades."""

import unittest

from bot.reroll import Rerolls, reroll_button
from bot.vision import Card, TextLine


class RerollTests(unittest.TestCase):
    def setUp(self):
        self.cards = (Card(1, "Earth Shock", "COMMON", True, .28, .54),
                      Card(2, "Lightning Bolt", "UNCOMMON", False, .50, .54),
                      Card(3, "Flame Shock", "COMMON", True, .72, .54))
        self.button = TextLine("Reroll 3 R", .68, .82, .99)

    def test_reads_only_live_counter_in_menu(self):
        self.assertEqual(reroll_button((self.button,)), (3, self.button))
        self.assertIsNone(reroll_button((TextLine("Reroll 3", .2, .92, 1),)))
        self.assertIsNone(reroll_button((TextLine("Reroll 3", .68, .82, .5),)))
        self.assertIsNone(reroll_button((TextLine("Reroll", .68, .82, 1),)))

    def test_one_roll_per_menu_and_waits_for_new_offer(self):
        rolls = Rerolls()
        rolls.observe_state("level_up", 10)
        self.assertEqual(rolls.choose_button("level_up", self.cards, self.cards[1],
                                             (self.button,), set()), self.button)
        rolls.clicked("level_up", self.cards, (self.button,), 10)
        self.assertEqual((rolls.remaining, rolls.spell_used), (2, 1))
        self.assertFalse(rolls.offer_ready(self.cards, (self.button,), 10.5))
        changed = (Card(1, "Healing Wave", "COMMON", True, .28, .54),
                   self.cards[1], self.cards[2])
        self.assertTrue(rolls.offer_ready(changed, (TextLine("Reroll 2", .68, .82, 1),), 10.6))
        self.assertIsNone(rolls.choose_button("level_up", changed, changed[0],
                                               (self.button,), set()))
        rolls.observe_state("playing", 11)
        rolls.observe_state("level_up", 11.5)
        self.assertIsNone(rolls.choose_button("level_up", self.cards, self.cards[1],
                                               (self.button,), set()))
        rolls.observe_state("playing", 12)
        rolls.observe_state("playing", 15)
        rolls.observe_state("level_up", 16)
        self.assertIsNone(rolls.choose_button("level_up", changed, changed[0],
                                               (TextLine("Reroll 2", .68, .82, 1),), set()))
        self.assertEqual(rolls.remaining, 2)

    def test_shared_budget_reserves_one_for_items_and_never_uses_stale_counter(self):
        rolls = Rerolls()
        for before, t in ((3, 10), (2, 20)):
            rolls.observe_state("level_up", t)
            line = TextLine(f"Reroll {before}", .68, .82, 1)
            self.assertIsNotNone(rolls.choose_button("level_up", self.cards, self.cards[1],
                                                       (line,), set()))
            rolls.clicked("level_up", self.cards, (line,), t)
            rolls.observe_state("playing", t + .5)
            rolls.observe_state("playing", t + 4)
        rolls.observe_state("level_up", 25)
        self.assertIsNone(rolls.choose_button("level_up", self.cards, self.cards[1],
                                               (TextLine("Reroll 1", .68, .82, 1),), set()))
        rolls.observe_state("treasure", 26)
        items = (Card(1, "Lifegiving Gem", "COMMON", False, .28, .54),
                 Card(2, "Hand of Justice", "EPIC", False, .50, .54),
                 Card(3, "Talisman of Ephemeral", "COMMON", False, .72, .54))
        last = TextLine("Reroll 1", .68, .82, 1)
        self.assertIsNotNone(rolls.choose_button("treasure", items, items[2], (last,),
                                                   {"talisman of ephemeral power"}))
        rolls.clicked("treasure", items, (last,), 30)
        self.assertEqual(rolls.remaining, 0)
        rolls.observe_state("level_up", 31)
        self.assertIsNone(rolls.choose_button("level_up", self.cards, self.cards[1],
                                               (self.button,), set()))

    def test_keeps_requested_skills_and_new_favorite_items(self):
        rolls = Rerolls()
        healing = Card(2, "Healing Wave", "COMMON", True, .50, .54)
        spells = (self.cards[0], healing, self.cards[2])
        self.assertIsNone(rolls.choose_button("level_up", spells, healing,
                                               (self.button,), set()))
        ring = Card(2, "Master Dragonslayer's", "COMMON", False, .50, .54)
        items = (self.cards[0], ring, self.cards[2])
        self.assertIsNone(rolls.choose_button("treasure", items, ring,
                                               (self.button,), set()))

    def test_failed_or_slow_roll_uses_current_offer_without_a_second_roll(self):
        rolls = Rerolls()
        rolls.observe_state("level_up", 10)
        rolls.clicked("level_up", self.cards, (self.button,), 10)
        self.assertFalse(rolls.offer_ready(self.cards, (self.button,), 11))
        self.assertTrue(rolls.offer_ready(self.cards, (self.button,), 11.5))
        self.assertIsNone(rolls.choose_button("level_up", self.cards, self.cards[1],
                                               (self.button,), set()))


if __name__ == "__main__":
    unittest.main()
