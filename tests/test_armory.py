"""Recognize equipped badges even when Brave softens their edges."""

import unittest

from bot.armory import equipped_row


class EquippedBadgeTests(unittest.TestCase):
    def test_selects_small_real_badge(self):
        self.assertEqual(equipped_row([0, 0, 3, 0, 0, 0, 0]), 2)

    def test_ignores_item_glint_when_stronger_badge_exists(self):
        self.assertEqual(equipped_row([4, 15, 0, 0, 0, 0, 0]), 1)

    def test_refuses_ambiguous_badges(self):
        self.assertIsNone(equipped_row([3, 2, 0, 0, 0, 0, 0]))


if __name__ == "__main__":
    unittest.main()
