"""Focus guarded mouse clicks in the visible Brave game client."""

from __future__ import annotations

import time

import win32api
import win32con

from bot.cdp import CdpSession
from bot.window import client_bounds, game_is_foreground


def move_client(hwnd: int | CdpSession, x: int, y: int) -> bool:
    if not game_is_foreground(hwnd):
        return False
    if isinstance(hwnd, CdpSession):
        hwnd.move(x, y)
        return True
    bounds = client_bounds(hwnd)
    if not (0 <= x < bounds.width and 0 <= y < bounds.height):
        raise ValueError(f"Position outside game client: {(x, y)}")
    win32api.SetCursorPos((bounds.left + x, bounds.top + y))
    time.sleep(0.04)
    return game_is_foreground(hwnd)


def click_client(hwnd: int | CdpSession, x: int, y: int, *, button: str = "left") -> bool:
    if isinstance(hwnd, CdpSession):
        if not game_is_foreground(hwnd):
            return False
        hwnd.click(x, y, button=button)
        return True
    if not move_client(hwnd, x, y):
        return False
    if button not in {"left", "right"}:
        raise ValueError(f"Unsupported mouse button: {button}")
    down, up = ((win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP) if button == "left"
                else (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP))
    win32api.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.05)
    win32api.mouse_event(up, 0, 0, 0, 0)
    return True
