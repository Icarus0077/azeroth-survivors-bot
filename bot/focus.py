"""Keep one visible elite or boss in range before returning to loot routes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

from bot.bosses import BossRoute, _defeat_notice, _name_matches
from bot.zoneguide import Reading


@dataclass
class GuidedFocus:
    """Keep the same ZoneGuide life through menus, dodges and missing positions."""
    lock: Reading | None = None
    released_serial: int | None = None

    def release(self) -> None:
        if self.lock:
            self.released_serial = self.lock.serial
            self.lock = None

    def observe(self, sample: Reading, route: BossRoute) -> Reading:
        previous = self.lock
        if previous:
            boss = previous.kind in ("boss", "finalBoss")
            # An unrelated elite kill or a restarted serial cannot advance
            # the boss route. Only the consecutive dead schedule rows do.
            slain = (route.next_index > previous.bosses if boss
                     else sample.kills > previous.kills)
            # ZoneGuide 1.1 can hand over a guardian beyond 22 m to a
            # live scheduled boss between frames. The kill count stays put.
            handover = (previous.kind == "guardian" and sample.serial > previous.serial
                        and sample.zone == previous.zone and route.next_index < 5
                        and sample.bosses == route.next_index
                        and sample.kind == ("finalBoss" if route.next_index == 4 else "boss"))
            if not (slain or handover):
                if (sample.serial, sample.kind) == (previous.serial, previous.kind):
                    return sample
                # Never steer toward a substitute or reuse an old position.
                return replace(sample, kind=previous.kind, serial=previous.serial, target=None)
            self.release()

        # A due timer can precede the first packet of an existing elite
        # fight. ZoneGuide cannot release that enemy until it is dead.
        # Only an actual boss engagement takes precedence over that packet.
        if ((sample.kind and sample.serial == self.released_serial)
                or (sample.kind in ("elite", "guardian") and route.seen)
                or (sample.kind == "finalBoss" and route.next_index != 4)
                or (sample.kind == "boss" and route.next_index >= 4)):
            return replace(sample, kind=None, target=None)
        if sample.kind:
            self.lock = replace(sample, bosses=route.next_index)
        return sample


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
