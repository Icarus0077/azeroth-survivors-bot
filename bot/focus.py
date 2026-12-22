"""Keep one visible elite or boss in range before returning to loot routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass
class FoeFocus:
    name: str | None = None
    last_seen: float = float("-inf")
    slain_notice_visible: bool = False
    grace_seconds: float = 6.0

    @property
    def active(self) -> bool:
        return self.name is not None

    def update(self, *, visible: bool, name: str | None, messages: Iterable[str],
               now: float, allow_new: bool = True) -> str | None:
        """Return a transition; brief bar loss never immediately changes targets."""
        name = name.strip() if name else None
        messages = tuple(messages)
        if self.name is None:
            if not visible or not allow_new:
                return None
            self.name = name or "visible foe"
            self.last_seen = now
            self.slain_notice_visible = self.name != "visible foe" and any(
                f"{self.name.lower()} is slain" in message.lower() for message in messages)
            return "engaged"

        notice = self.name != "visible foe" and any(
            f"{self.name.lower()} is slain" in message.lower() for message in messages)
        if not visible and notice and not self.slain_notice_visible:
            self.name = None
            self.slain_notice_visible = False
            return "slain"
        self.slain_notice_visible = notice

        if visible and (name is None or name.casefold() == self.name.casefold()
                        or self.name == "visible foe"):
            if self.name == "visible foe" and name:
                self.slain_notice_visible = any(
                    f"{name.lower()} is slain" in message.lower() for message in messages)
            self.name = name or self.name
            self.last_seen = now
            return None
        if now - self.last_seen < self.grace_seconds:
            return None
        if visible:
            if not allow_new:
                self.name = None
                self.slain_notice_visible = False
                return "cache"
            self.name = name or "visible foe"
            self.last_seen = now
            self.slain_notice_visible = self.name != "visible foe" and any(
                f"{self.name.lower()} is slain" in message.lower() for message in messages)
            return "next"
        self.name = None
        self.slain_notice_visible = False
        return "lost"
