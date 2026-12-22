"""Find and capture the user's visible Brave game window."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import time

import mss
from PIL import Image
import win32con
import win32gui

from bot.cdp import CdpSession, VIEW_WIDTH, VIEW_HEIGHT, CHROME_TOP


def enable_dpi_awareness() -> None:
    """Keep Win32 coordinates aligned with physical screenshot pixels."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


@dataclass(frozen=True)
class Bounds:
    left: int
    top: int
    width: int
    height: int

    def as_mss(self) -> dict[str, int]:
        return dict(left=self.left, top=self.top, width=self.width, height=self.height)


def _game_tab_active(hwnd: int) -> bool:
    title = win32gui.GetWindowText(hwnd)
    return "Azeroth Survivors" in title and "Brave" in title


def find_game_window() -> int:
    matches: list[int] = []

    def visit(hwnd: int, _unused: object) -> None:
        if not win32gui.IsWindowVisible(hwnd):
            return
        if _game_tab_active(hwnd):
            matches.append(hwnd)

    win32gui.EnumWindows(visit, None)
    if len(matches) != 1:
        raise RuntimeError(f"Expected one Azeroth Survivors Brave window, found {len(matches)}")
    return matches[0]


def game_is_foreground(hwnd: int | CdpSession) -> bool:
    if isinstance(hwnd, CdpSession):
        return not hwnd.closed
    foreground = win32gui.GetForegroundWindow()
    # Brave keeps the same window handle when the user switches tabs.
    return bool(foreground and win32gui.GetAncestor(foreground, win32con.GA_ROOT) == hwnd
                and _game_tab_active(hwnd))


def activate_game_window(hwnd: int | CdpSession) -> bool:
    """Bring the game forward when the user explicitly starts the bot."""
    if isinstance(hwnd, CdpSession):
        return not hwnd.closed
    if not win32gui.IsWindow(hwnd):
        return False
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.BringWindowToTop(hwnd)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        return False
    time.sleep(0.2)
    return game_is_foreground(hwnd)


def restore_from_assistant_window(hwnd: int | CdpSession, *, occluded: bool = False) -> bool:
    """Resume a run if this assistant's own window briefly covered the game."""
    if isinstance(hwnd, CdpSession):
        return False
    foreground = win32gui.GetForegroundWindow()
    if not occluded and win32gui.GetWindowText(foreground) not in {"ChatGPT", "Codex"}:
        return False
    return activate_game_window(hwnd)


def client_bounds(hwnd: int | CdpSession) -> Bounds:
    if isinstance(hwnd, CdpSession):
        return Bounds(0, 0, VIEW_WIDTH, VIEW_HEIGHT + CHROME_TOP)
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("The game window has closed")
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, right, bottom = win32gui.GetClientRect(hwnd)
    if right <= 0 or bottom <= 0:
        raise RuntimeError("The game window has no visible client area")
    return Bounds(left, top, right, bottom)


def capture_client(hwnd: int | CdpSession, grabber: mss.MSS) -> Image.Image:
    if isinstance(hwnd, CdpSession):
        return hwnd.capture()
    if not game_is_foreground(hwnd):
        raise RuntimeError("Game window lost focus; capture paused")
    shot = grabber.grab(client_bounds(hwnd).as_mss())
    if not game_is_foreground(hwnd):
        raise RuntimeError("Game window lost focus during capture")
    return Image.frombytes("RGB", shot.size, shot.rgb)
