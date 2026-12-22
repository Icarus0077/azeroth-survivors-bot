"""Recognize equipped badges even when Brave softens their edges."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image

from bot.armory import equipped_row
from bot.equipment_flow import _leave_result_screen


class EquippedBadgeTests(unittest.TestCase):
    def test_selects_small_real_badge(self):
        self.assertEqual(equipped_row([0, 0, 3, 0, 0, 0, 0]), 2)

    def test_ignores_item_glint_when_stronger_badge_exists(self):
        self.assertEqual(equipped_row([4, 15, 0, 0, 0, 0, 0]), 1)

    def test_refuses_ambiguous_badges(self):
        self.assertIsNone(equipped_row([3, 2, 0, 0, 0, 0, 0]))


class ResultNavigationTests(unittest.TestCase):
    def test_retries_main_menu_when_first_result_click_is_ignored(self):
        image = Image.new("RGB", (10, 10))
        screens = iter(("defeat", "defeat", "defeat", "main_menu"))
        read_until = Mock(side_effect=lambda *_args, **_kwargs:
                          (image, Mock(state=next(screens))))
        log = Mock()
        with patch("bot.equipment_flow._click_label", return_value=True) as click, patch(
                "bot.equipment_flow.time.sleep"):
            _, observation = _leave_result_screen(
                42, image, Mock(state="defeat"), read_until, log)
        self.assertEqual(observation.state, "main_menu")
        self.assertEqual(click.call_count, 2)
        log.assert_called_once_with("result_still_open", attempt=1)


if __name__ == "__main__":
    unittest.main()
