"""Guarded Windows key input. F8 stops an active run."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from threading import Event
import time

import win32api
import win32con

from bot.cdp import CdpSession
from bot.window import game_is_foreground


ULONG_PTR = ctypes.c_size_t
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
INPUT_KEYBOARD = 1
VK_F8 = 0x77


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]


_send_input = ctypes.windll.user32.SendInput
_send_input.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_send_input.restype = wintypes.UINT


def _send_key(vk: int, key_up: bool) -> None:
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if key_up else 0)
    event = INPUT(type=INPUT_KEYBOARD, u=INPUTUNION(ki=KEYBDINPUT(0, scan, flags, 0, 0)))
    if _send_input(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
        raise ctypes.WinError()


class GameKeyboard:
    def __init__(self, hwnd: int | CdpSession, stop_event: Event | None = None):
        self.hwnd = hwnd
        self.stop_event = stop_event
        self.held: set[int] = set()

    def _has_focus(self) -> bool:
        if not game_is_foreground(self.hwnd):
            self.release_all()
            return False
        return True

    def hold(self, vk: int) -> None:
        if self.stop_requested() or not self._has_focus():
            return
        if vk not in self.held:
            if isinstance(self.hwnd, CdpSession):
                self.hwnd.key(vk, up=False)
            else:
                _send_key(vk, False)
            self.held.add(vk)

    def release(self, vk: int) -> None:
        if vk in self.held:
            if isinstance(self.hwnd, CdpSession):
                self.hwnd.key(vk, up=True)
            else:
                _send_key(vk, True)
            self.held.remove(vk)

    def release_all(self) -> None:
        for vk in tuple(self.held):
            self.release(vk)

    def tap(self, vk: int, seconds: float = 0.06) -> None:
        self.hold(vk)
        try:
            deadline = time.monotonic() + seconds
            while vk in self.held and time.monotonic() < deadline:
                if self.stop_requested() or not self._has_focus():
                    break
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        finally:
            self.release(vk)

    def stop_requested(self) -> bool:
        return bool((self.stop_event is not None and self.stop_event.is_set()) or
                    (win32api.GetAsyncKeyState(VK_F8) & 0x8000))

    def __enter__(self) -> "GameKeyboard":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release_all()


VK = {
    "W": ord("W"),
    "S": ord("S"),
    "A": ord("A"),
    "D": ord("D"),
    "Q": ord("Q"),
    "E": ord("E"),
    "1": ord("1"),
    "2": ord("2"),
    "3": ord("3"),
    "R": ord("R"),
    "ENTER": win32con.VK_RETURN,
    "SPACE": win32con.VK_SPACE,
    "ESCAPE": win32con.VK_ESCAPE,
    "UP": win32con.VK_UP,
}
