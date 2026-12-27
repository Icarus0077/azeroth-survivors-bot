"""Keep one visible elite or boss in range before returning to loot routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from bot.bosses import _defeat_notice, _name_matches


@dataclass
class FoeFocus:
    name: str | None = None
    last_seen: float = float("-inf")
    slain_notice_visible: bool = False
    grace_seconds: float = 6.0
    searching: bool = False

    @property
    def active(self) -> bool:
        return self.name is not None

    def update(self, *, visible: bool, name: str | None, messages: Iterable[str],
               now: float, allow_new: bool = True) -> str | None:
        """A missing bar starts a search. Only a fresh kill unlocks a named foe."""
        name = name.strip() if name else None
        messages = tuple(messages)
        if self.name is None:
            if not visible or not allow_new:
                return None
            self.name = name or "visible foe"
            self.last_seen = now
            self.searching = False
            self.slain_notice_visible = self.name != "visible foe" and any(
                _defeat_notice(self.name, message) for message in messages)
            return "engaged"

        notice = self.name != "visible foe" and any(
            _defeat_notice(self.name, message) for message in messages)
        same = bool(visible and name and _name_matches(self.name, name))
        if not same and notice and not self.slain_notice_visible:
            self.name = None
            self.searching = False
            self.slain_notice_visible = False
            return "slain"
        self.slain_notice_visible = notice

        if same or (visible and self.name == "visible foe"):
            if self.name == "visible foe" and name:
                self.slain_notice_visible = any(
                    _defeat_notice(name, message) for message in messages)
                self.name = name
            self.last_seen = now
            was_searching, self.searching = self.searching, False
            return "reacquired" if was_searching else None
        if self.searching or now - self.last_seen < self.grace_seconds:
            return None
        if self.name == "visible foe":
            # A nameless flash cannot be identified again in chat.
            self.name = None
            return "unidentified"
        self.searching = True
        return "searching"
