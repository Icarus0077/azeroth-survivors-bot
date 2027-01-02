"""Follow the four timed bosses and the final boss in each zone."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re

from bot.vision import TextLine


EARLY = (3, 6, 9, 12, 16)
MIDDLE = (4, 7, 11, 14, 18)
LATE = (4, 8, 12, 16, 20)

# Arrival order shown in the game's zone timeline. The fifth entry is the
# final boss; the first four drop upgrades that help with that last fight.
ZONE_BOSSES: dict[str, tuple[tuple[int, str], ...]] = {
    "Elwynn Forest": tuple(zip(EARLY, ("Hogger", "Mother Fang", "Rhahk'Zor", "Mr. Smite", "Edwin VanCleef"))),
    "Duskwood": tuple(zip(EARLY, ("Naraxis", "Mor'Ladim", "Stitches", "Lupos", "Morbent Fel"))),
    "Warsong Gulch": tuple(zip(EARLY, ("Doomguard Commander", "Mannoroth's Herald", "Varimathras", "Lord Hel'nurath", "Lord Kazzak"))),
    "Un'Goro Crater": tuple(zip(EARLY, ("Ravasaur Matriarch", "Uhk'loc", "Lar'korwi", "Tyrant Devilsaur", "King Mosh"))),
    "Arathi Basin": tuple(zip(MIDDLE, ("Kovork", "Nimar the Slayer", "Marez Cowl", "Lord Falconcrest", "Lord Aliden Perenolde"))),
    "Feralas": tuple(zip(MIDDLE, ("Zevrim Thornhoof", "Alzzin the Wildshaper", "Tendris Warpwood", "Immol'thar", "King Gordok"))),
    "Gurubashi Arena": tuple(zip(MIDDLE, ("High Priestess Jeklik", "High Priest Venoxis", "Bloodlord Mandokir", "Jin'do the Hexxer", "Hakkar the Soulflayer"))),
    "Scarlet Monastery": tuple(zip(MIDDLE, ("Houndmaster Loksey", "Arcanist Doan", "Herod", "Scarlet Commander Mograine", "High Inquisitor Whitemane"))),
    "Alterac Valley": tuple(zip(LATE, ("Korrak the Bloodrager", "Ivus the Forest Lord", "Lokholar the Ice Lord", "Glacius the Frozen Titan", "Azuregos"))),
    "Blackrock Mountain": tuple(zip(LATE, ("General Angerforge", "Warchief Rend Blackhand", "Emperor Dagran Thaurissan", "Majordomo Executus", "Nefarian"))),
    "Scholomance": tuple(zip(LATE, ("Kirtonos the Herald", "Ras Frostwhisper", "Doctor Theolen Krastinov", "Lord Alexei Barov", "Darkmaster Gandling"))),
    "Gates of Ahn'Qiraj": tuple(zip(LATE, ("Kurinnaxx", "General Rajaxx", "Princess Huhuran", "Ossirian the Unscarred", "C'Thun"))),
    "Naxxramas": tuple(zip(LATE, ("Anub'Rekhan", "Noth the Plaguebringer", "Patchwerk", "Sapphiron", "Kel'Thuzad"))),
}


def _plain(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _name_matches(expected: str, seen: str) -> bool:
    left, right = _plain(expected), _plain(seen)
    return bool(left and right and (left == right or SequenceMatcher(None, left, right).ratio() >= .83))


def _defeat_notice(expected: str, text: str) -> bool:
    plain = _plain(text)
    match = re.search(r"\b(?:is defeated|is slain|has been defeated)\b", plain)
    name = _plain(expected)
    if match:
        prefix = plain[:match.start()].strip()
        if prefix.endswith(name) or _name_matches(expected, prefix):
            return True
    # In a crowded fight OCR can merge the whole red centre message into one
    # word: "NimargtheeSlayertisadefeated!". Keep the defeat verb mandatory.
    compact = "".join(re.findall(r"[a-z0-9]+", text.casefold()))
    wanted = name.replace(" ", "")
    for verb in ("defeated", "slain"):
        position = compact.find(verb)
        if position < 0:
            continue
        prefix = compact[:position]
        for trim in range(6):
            candidate = prefix[:-trim] if trim else prefix
            if (len(candidate) >= max(3, len(wanted) - 3)
                    and SequenceMatcher(None, wanted, candidate).ratio() >= .80):
                return True
    return False


def _kill_evidence(expected: str, lines: tuple[TextLine, ...], *, seen: bool,
                   bar_visible: bool, bar_name: str | None) -> bool:
    if any(_defeat_notice(expected, line.text) for line in lines):
        return True
    if not seen or (bar_visible and bar_name and _name_matches(expected, bar_name)):
        return False
    chat = (_plain(line.text) for line in lines if line.x < .6 and line.y > .75)
    messages = tuple(chat)
    death_cry = any("impossible" in message and "yells" in message
                    and _name_matches(expected, message.split("yells", 1)[0])
                    for message in messages)
    reward = any("receive loot" in message or
                 ("earn" in message and "marks" in message) for message in messages)
    return death_cry and reward


def _zone_in_text(text: str) -> str | None:
    match = re.search(r"\benters (.+?)\.\s*move to begin\b", text, re.IGNORECASE)
    if not match:
        return None
    return next((zone for zone in ZONE_BOSSES if _name_matches(zone, match.group(1))), None)


@dataclass(frozen=True)
class BossEvent:
    kind: str
    boss: str | None
    number: int


@dataclass
class BossRoute:
    zone: str | None = None
    next_index: int = 0
    seconds: int = 0
    seen: bool = False
    due_announced: bool = False
    repeat_index: int | None = None
    repeat_notice_visible: bool = False
    notice_visible: bool = False
    last_defeat_seconds: dict[int, int] = field(default_factory=dict)

    @property
    def current(self) -> str | None:
        if self.zone is None or self.next_index >= 5:
            return None
        return ZONE_BOSSES[self.zone][self.next_index][1]

    @property
    def target(self) -> str | None:
        if self.repeat_index is not None and self.zone is not None:
            return ZONE_BOSSES[self.zone][self.repeat_index][1]
        return self.current

    @property
    def target_number(self) -> int:
        return (self.repeat_index if self.repeat_index is not None else self.next_index) + 1

    @property
    def due(self) -> bool:
        if self.repeat_index is not None or self.seen:
            return True
        if self.current is None:
            return False
        return self.seconds >= ZONE_BOSSES[self.zone][self.next_index][0] * 60

    def confirm_schedule(self, cleared: int) -> tuple[BossEvent, ...]:
        """Recover missed defeat banners from the consecutive dead schedule entries."""
        events = []
        if self.zone and self.next_index < cleared <= 5:
            while self.next_index < cleared:
                events.append(BossEvent("defeated", self.current, self.next_index + 1))
                self.last_defeat_seconds[self.next_index] = self.seconds
                self.next_index += 1
            self.seen = self.due_announced = self.notice_visible = False
        return tuple(events)

    def guided_contact(self, kind: str | None) -> tuple[BossEvent, ...]:
        """A live ZoneGuide lock can arrive before the next full clock read."""
        if self.seen or not self.current or kind != ("finalBoss" if self.next_index == 4 else "boss"):
            return ()
        events = []
        if not self.due_announced:
            events.append(BossEvent("due", self.current, self.target_number))
        self.due_announced = self.seen = True
        events.append(BossEvent("engaged", self.current, self.target_number))
        return tuple(events)

    def centre_defeat(self, lines: tuple[TextLine, ...]) -> bool:
        """Only the live central banner can replace missing schedule data."""
        return bool(self.target and any(.2 < line.x < .8 and .2 < line.y < .6
                                        and _defeat_notice(self.target, line.text) for line in lines))

    def update(self, *, lines: tuple[TextLine, ...], seconds: int,
               bar_visible: bool, bar_name: str | None,
               guided: bool = False, busy: bool = False) -> tuple[BossEvent, ...]:
        self.seconds = max(self.seconds, seconds)
        events: list[BossEvent] = []

        if self.zone is None:
            self.zone = next((zone for line in lines if (zone := _zone_in_text(line.text))), None)
            if self.zone is None and bar_visible and bar_name:
                for zone, schedule in ZONE_BOSSES.items():
                    for index, (_, boss) in enumerate(schedule):
                        if _name_matches(boss, bar_name):
                            self.zone = zone
                            if not guided:
                                self.next_index = index
                            break
                    if self.zone is not None:
                        break
            if self.zone is not None:
                events.append(BossEvent("zone", self.current, self.next_index + 1))

        if self.zone is None:
            return tuple(events)

        # A banner tells us who is on screen, not which enemy the guide is
        # following. The live lock and the schedule settle that on every
        # frame, including quick dodges. Never override them with old chat.
        if guided:
            if self.due and not self.due_announced:
                self.due_announced = True
                events.append(BossEvent("due", self.target, self.target_number))
            return tuple(events)

        current = self.current
        current_spawn = (ZONE_BOSSES[self.zone][self.next_index][0] * 60
                         if current else None)
        current_centre_defeat = bool(self.repeat_index is None and current_spawn is not None
                                     and self.seconds >= current_spawn - 20 and self.centre_defeat(lines))

        # Finish an engaged boss before switching to one that has returned.
        # A different nameplate can briefly replace the current one while the
        # current boss is still alive. Keep searching for the locked target.
        # A return can take priority before the next scheduled boss is engaged.
        if (self.repeat_index is None and not current_centre_defeat and not busy
                and not (self.due and self.seen)
                and bar_visible and bar_name):
            for index in range(min(self.next_index, 4)):
                previous = ZONE_BOSSES[self.zone][index][1]
                last_kill = self.last_defeat_seconds.get(index, -10_000)
                if self.seconds - last_kill >= 20 and _name_matches(previous, bar_name):
                    self.repeat_index = index
                    self.seen = True
                    self.repeat_notice_visible = _kill_evidence(
                        previous, lines, seen=True, bar_visible=True, bar_name=bar_name)
                    events.append(BossEvent("returned", previous, index + 1))
                    return tuple(events)

        if self.repeat_index is not None:
            index = self.repeat_index
            boss = ZONE_BOSSES[self.zone][index][1]
            evidence = _kill_evidence(boss, lines, seen=True,
                                      bar_visible=bar_visible, bar_name=bar_name)
            centre_notice = self.centre_defeat(lines)
            fresh_notice = centre_notice or (evidence and not self.repeat_notice_visible)
            self.repeat_notice_visible = evidence
            if fresh_notice:
                events.append(BossEvent("defeated_again", boss, index + 1))
                self.last_defeat_seconds[index] = self.seconds
                self.repeat_index = None
                self.repeat_notice_visible = False
                self.seen = False
                return tuple(events)
            else:
                return tuple(events)

        boss = self.current
        if boss is None:
            return tuple(events)

        spawn = ZONE_BOSSES[self.zone][self.next_index][0] * 60
        # A stale chat line from before this encounter must not count. A new
        # centre-screen defeat notice can still confirm a kill if the health
        # bar was hidden by effects throughout the fight.
        notice = _kill_evidence(boss, lines, seen=self.seen,
                                bar_visible=bar_visible, bar_name=bar_name)
        fresh = current_centre_defeat or (self.seen and notice and not self.notice_visible
                                          and not self.visible(bar_visible, bar_name))
        self.notice_visible = notice
        if self.seconds >= spawn - 20 and fresh:
            events.append(BossEvent("defeated", boss, self.next_index + 1))
            self.last_defeat_seconds[self.next_index] = self.seconds
            self.next_index += 1
            self.seen = self.notice_visible = False
            self.due_announced = False
            boss = self.current
            if boss is None:
                return tuple(events)

        if self.due and not self.due_announced:
            self.due_announced = True
            events.append(BossEvent("due", boss, self.next_index + 1))
        if (self.due and not self.seen and not busy and bar_visible and bar_name
                and _name_matches(boss, bar_name)):
            self.seen = True
            events.append(BossEvent("engaged", boss, self.next_index + 1))
        return tuple(events)

    def visible(self, bar_visible: bool, bar_name: str | None) -> bool:
        return bool(self.due and bar_visible and bar_name and self.target
                    and _name_matches(self.target, bar_name))
