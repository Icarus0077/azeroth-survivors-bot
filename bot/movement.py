"""Timed movement independent of OCR latency, with boundary recovery."""

from __future__ import annotations

import time

from bot.keyboard import GameKeyboard, VK
from bot.minimap import CacheBearing
from bot.terrain import WaterEstimate
from bot.window import game_is_foreground


class Movement:
    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.last_recovery = float("-inf")
        self.shore_direction: str | None = None
        self.shore_escape_until = float("-inf")
        self.water_attempts = 0
        self.best_underfoot = float("inf")
        self.avoid_cache_until = float("-inf")
        self.last_cache_key: str | None = None
        self.cache_best_distance = float("inf")
        self.cache_progress_at = time.monotonic()
        self.roam_phase = 0
        self.roam_phase_since = time.monotonic()

    def _wait(self, keyboard: GameKeyboard, seconds: float) -> str | None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if keyboard.stop_requested():
                keyboard.release_all()
                return "stop"
            if not game_is_foreground(self.hwnd):
                keyboard.release_all()
                return "focus_lost"
            time.sleep(max(0.0, min(0.05, deadline - time.monotonic())))
        return None

    def step(self, keyboard: GameKeyboard, boundary_message: bool, water: WaterEstimate,
             cache: CacheBearing | None) -> str:
        if water.risk:
            now = time.monotonic()
            self.avoid_cache_until = now + 20
            self.shore_escape_until = now + 8
            if self.shore_direction is None:
                self.shore_direction = "A" if water.left <= water.right else "D"
                self.best_underfoot = water.underfoot
                self.water_attempts = 0
            elif water.underfoot < self.best_underfoot - .08:
                self.best_underfoot = water.underfoot
                self.water_attempts = 0
            else:
                self.water_attempts += 1
                if self.water_attempts >= 3:
                    self.shore_direction = "D" if self.shore_direction == "A" else "A"
                    self.water_attempts = 0
            keyboard.release_all()
            side = VK[self.shore_direction]
            keyboard.hold(side)
            if reason := self._wait(keyboard, 0.9):
                return reason
            keyboard.release(side)
            return "water_avoidance"
        if self.shore_direction is not None and time.monotonic() < self.shore_escape_until:
            keyboard.release_all()
            keyboard.hold(VK[self.shore_direction])
            if reason := self._wait(keyboard, 0.8):
                return reason
            keyboard.release_all()
            return "shore_escape"
        self.shore_direction = None
        if boundary_message and time.monotonic() - self.last_recovery > 12:
            self.last_recovery = time.monotonic()
            self.roam_phase = (self.roam_phase + 2) % 4
            self.roam_phase_since = time.monotonic()
            keyboard.release_all()
            keyboard.hold(VK["S"])
            if reason := self._wait(keyboard, 0.6):
                return reason
            keyboard.release(VK["S"])
            keyboard.hold(VK["D"])
            if reason := self._wait(keyboard, 0.6):
                return reason
            keyboard.release(VK["D"])
            return "boundary_recovery"
        if cache is not None and time.monotonic() > self.avoid_cache_until:
            now = time.monotonic()
            if cache.distance < self.cache_best_distance - 1.5 or cache.distance > self.cache_best_distance + 18:
                self.cache_best_distance = cache.distance
                self.cache_progress_at = now
            elif now - self.cache_progress_at > 9:
                self.avoid_cache_until = now + 20
                self.cache_best_distance = float("inf")
                self.cache_progress_at = now
                keyboard.release_all()
                keyboard.hold(VK["S"])
                if reason := self._wait(keyboard, 0.5):
                    return reason
                keyboard.release(VK["S"])
                side = "A" if cache.right < 0 else "D"
                keyboard.hold(VK[side])
                if reason := self._wait(keyboard, 0.9):
                    return reason
                keyboard.release(VK[side])
                return "cache_stuck"
            if abs(cache.right) > abs(cache.forward) * 0.75:
                key = "D" if cache.right > 0 else "A"
            else:
                key = "W" if cache.forward > 0 else "S"
            self.last_cache_key = key
            keyboard.hold(VK[key])
            if reason := self._wait(keyboard, 0.45 if cache.distance < 40 else 0.7):
                return reason
            keyboard.release(VK[key])
            return "cache_seek"
        if time.monotonic() - self.roam_phase_since > 7:
            self.roam_phase = (self.roam_phase + 1) % 4
            self.roam_phase_since = time.monotonic()
        keyboard.release_all()
        key = ("W", "D", "S", "A")[self.roam_phase]
        keyboard.hold(VK[key])
        if reason := self._wait(keyboard, 0.8):
            return reason
        keyboard.release(VK[key])
        return "move"
