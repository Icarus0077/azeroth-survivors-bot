"""Keep OCR mistakes from advancing a run's boss schedule."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GameClock:
    max_seconds: int = 45 * 60
    seconds: int = 0
    last_at: float | None = None
    pending: tuple[int, float] | None = None

    def update(self, raw: str | None, now: float) -> bool:
        """Accept only a valid, plausible game timer reading."""
        if raw is None or len(raw) != 5 or raw[2] != ":":
            return False
        minute, second = raw.split(":")
        if not (minute.isascii() and second.isascii()
                and minute.isdigit() and second.isdigit()):
            return False
        minute_value, second_value = int(minute), int(second)
        value = minute_value * 60 + second_value
        if second_value >= 60 or value > self.max_seconds:
            return False

        if self.last_at is None:
            # A fresh run starts near 00:00. When attaching mid-run, require
            # two consistent readings before trusting an already large clock.
            if value > 60:
                if self.pending is None:
                    self.pending = (value, now)
                    return False
                earlier, at = self.pending
                if value < earlier or value - earlier > max(6, int(now - at) + 3):
                    self.pending = (value, now)
                    return False
            self.pending = None
        elif value < self.seconds or value - self.seconds > max(6, int(now - self.last_at) + 3):
            return False

        self.seconds = value
        self.last_at = now
        return True
