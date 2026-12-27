"""Keep the dedicated Brave tab controllable without desktop focus."""

import base64
from io import BytesIO
import unittest
from unittest.mock import MagicMock, Mock, patch

from PIL import Image

from bot.cdp import CdpSession, CHROME_TOP, VIEW_HEIGHT, VIEW_WIDTH, _endpoint
from bot.keyboard import GameKeyboard, VK
from bot.mouse import click_client, move_client
from bot.watch import wait_for_entry
from bot.window import activate_game_window, capture_client, game_is_foreground


def session_stub() -> CdpSession:
    session = CdpSession.__new__(CdpSession)
    session.closed = False
    session.css_width = VIEW_WIDTH
    session.css_height = VIEW_HEIGHT
    session.dpr = 1
    session.key = Mock()
    session.move = Mock()
    session.click = Mock()
    session.capture = Mock(return_value=Image.new("RGB", (VIEW_WIDTH, VIEW_HEIGHT + CHROME_TOP)))
    return session


class BackgroundInputTests(unittest.TestCase):
    def test_space_is_pressed_and_released_in_the_game_tab_only(self):
        session = session_stub()
        del session.key
        session.call = Mock()
        with patch("bot.keyboard._send_key") as desktop, GameKeyboard(session) as keyboard:
            keyboard.tap(VK["SPACE"], seconds=0)
        desktop.assert_not_called()
        events = [entry.args[1] for entry in session.call.call_args_list]
        self.assertEqual([e["type"] for e in events], ["rawKeyDown", "keyUp"])
        for event in events:
            self.assertEqual((event["key"], event["code"], event["windowsVirtualKeyCode"]),
                             (" ", "Space", 32))

    def test_selects_the_visible_game_tab_when_brave_restores_duplicates(self):
        profile = MagicMock()
        profile.__truediv__.return_value.read_text.return_value = "9222\n/devtools/browser/known"
        pages = [
            {"type": "page", "url": "https://wow.aethus.pl/",
             "webSocketDebuggerUrl": f"ws://127.0.0.1:9222/devtools/page/{index}"}
            for index in range(3)
        ]
        version = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/known"}
        with patch("bot.cdp._devtools_json", side_effect=[version, pages]), \
                patch("bot.cdp._tab_visibility", side_effect=["hidden", "visible", "hidden"]):
            self.assertEqual(_endpoint(profile), pages[1]["webSocketDebuggerUrl"])

    def test_ambiguous_restored_tabs_fail_without_choosing_a_run(self):
        profile = MagicMock()
        profile.__truediv__.return_value.read_text.return_value = "9222\n/devtools/browser/known"
        pages = [
            {"type": "page", "url": "https://wow.aethus.pl/",
             "webSocketDebuggerUrl": f"ws://127.0.0.1:9222/devtools/page/{index}"}
            for index in range(3)
        ]
        version = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/known"}
        with patch("bot.cdp._devtools_json", side_effect=[version, pages]), \
                patch("bot.cdp._tab_visibility", return_value="hidden"):
            with self.assertRaisesRegex(RuntimeError, "Activeer het gewenste tabblad"):
                _endpoint(profile)

    def test_keys_and_mouse_go_to_tab_without_windows_focus(self):
        session = session_stub()
        with patch("bot.window.win32gui.GetForegroundWindow", return_value=0):
            self.assertTrue(game_is_foreground(session))
            self.assertTrue(activate_game_window(session))
            with GameKeyboard(session) as keyboard:
                keyboard.hold(VK["W"])
                keyboard.release_all()
            self.assertTrue(move_client(session, 500, 700))
            self.assertTrue(click_client(session, 500, 700))
            self.assertEqual(capture_client(session, Mock()).size,
                             (VIEW_WIDTH, VIEW_HEIGHT + CHROME_TOP))
        self.assertEqual(session.key.call_args_list[0].args, (VK["W"],))
        self.assertEqual(session.key.call_args_list[0].kwargs, {"up": False})
        self.assertEqual(session.key.call_args_list[1].kwargs, {"up": True})
        session.click.assert_called_once_with(500, 700, button="left")

    def test_enter_is_detected_from_background_tab(self):
        session = session_stub()
        vision = Mock()
        vision.observe.side_effect = [Mock(state="ready"), Mock(state="ready")]
        with patch("bot.watch.mss.MSS"), patch("bot.watch.find_game_window") as find, \
                patch("bot.watch._stop_requested", return_value=False), \
                patch("bot.watch.time.sleep"):
            self.assertIs(wait_for_entry(vision, session=session), session)
        find.assert_not_called()

    def test_page_screenshot_has_original_hud_coordinates(self):
        session = session_stub()
        page = Image.new("RGB", (VIEW_WIDTH, VIEW_HEIGHT), (10, 20, 30))
        raw = BytesIO()
        page.save(raw, format="PNG")
        session.call = Mock(return_value={"data": base64.b64encode(raw.getvalue()).decode()})
        frame = CdpSession.capture(session)
        self.assertEqual(frame.size, (VIEW_WIDTH, VIEW_HEIGHT + CHROME_TOP))
        self.assertEqual(frame.getpixel((100, CHROME_TOP - 1)), (0, 0, 0))
        self.assertEqual(frame.getpixel((100, CHROME_TOP)), (10, 20, 30))

    def test_mouse_point_accounts_for_browser_dpi(self):
        session = session_stub()
        session.css_width = 1375
        session.css_height = 1023
        x, y = session._css_point(727, 791)
        self.assertAlmostEqual(x, 579, delta=1)
        self.assertAlmostEqual(y, 556, delta=1)


if __name__ == "__main__":
    unittest.main()
