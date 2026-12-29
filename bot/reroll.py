"""Spend the three shared rerolls on weak spell or jewelry offers."""

from __future__ import annotations

from dataclasses import dataclass
import re

from bot.vision import Card, PREFERRED_SPELLS, TextLine, canonical_spell, preferred_jewelry


def reroll_button(lines: tuple[TextLine, ...]) -> tuple[int, TextLine] | None:
    """Use the live menu counter; never assume the button is available."""
    for line in lines:
        if not (.3 < line.x < .9 and .70 < line.y < .88 and line.confidence >= .7):
            continue
        match = re.search(r"\breroll\s*([0-3])\b", line.text, re.IGNORECASE)
        if match:
            return int(match.group(1)), line
    return None


def _offer(cards: tuple[Card, ...]) -> tuple[tuple[str, str, bool], ...]:
    return tuple((card.name.casefold(), card.rarity, card.is_new) for card in cards)


def _worth_rerolling(state: str, cards: tuple[Card, ...], chosen: Card,
                     lines: tuple[TextLine, ...], known_items: set[str]) -> bool:
    if len(cards) < 3 or any(card.name == "UNKNOWN" for card in cards):
        return False
    if state == "level_up":
        # A requested spell or totem upgrade is already a useful result.
        if any(canonical_spell(card.name) in PREFERRED_SPELLS for card in cards):
            return False
        return canonical_spell(chosen.name) not in PREFERRED_SPELLS
    if state == "treasure":
        item = preferred_jewelry(chosen, lines)
        if item:
            return item in known_items
        if chosen.rarity in ("EPIC", "LEGENDARY"):
            return False
        column = " ".join(line.text.casefold() for line in lines
                          if abs(line.x - chosen.x) < .105 and .55 < line.y < .75)
        if ("max health" in column or "heals you" in column or
                "damage reduction" in column or "return to life" in column or
                re.search(r"\+\s*\d+\s*targets?\b", column) or "area of effect" in column):
            return False
        return True
    return False


@dataclass
class Rerolls:
    remaining: int = 3
    spell_used: int = 0
    state: str | None = None
    used_this_menu: bool = False
    pending: tuple[int, tuple[tuple[str, str, bool], ...], float] | None = None
    left_menu_at: float | None = None

    def observe_state(self, state: str, now: float) -> None:
        # OCR can briefly call a still-open menu "playing". Do not spend a
        # second roll on it when the overlay becomes readable again.
        if state in ("level_up", "treasure"):
            new_menu = state != self.state or (self.left_menu_at is not None
                                                and now - self.left_menu_at >= 3)
            if new_menu:
                self.used_this_menu = False
                self.pending = None
            self.state = state
            self.left_menu_at = None
        elif self.state is not None:
            if self.left_menu_at is None:
                self.left_menu_at = now
            elif now - self.left_menu_at >= 3:
                self.state = None
                self.used_this_menu = False
                self.pending = None
                self.left_menu_at = None

    def offer_ready(self, cards: tuple[Card, ...], lines: tuple[TextLine, ...], now: float) -> bool:
        """Wait for the new offer, with a fallback if the click did not work."""
        if self.pending is None:
            return True
        before, signature, at = self.pending
        button = reroll_button(lines)
        changed = _offer(cards) != signature or (button is not None and button[0] < before)
        if changed or now - at >= 1.5:
            self.pending = None
            return True
        return False

    def choose_button(self, state: str, cards: tuple[Card, ...], chosen: Card,
                      lines: tuple[TextLine, ...], known_items: set[str]) -> TextLine | None:
        button = reroll_button(lines)
        if (self.used_this_menu or self.remaining <= 0 or button is None or button[0] <= 0 or
                (state == "level_up" and self.spell_used >= 2)):
            return None
        self.remaining = min(self.remaining, button[0])
        return button[1] if _worth_rerolling(state, cards, chosen, lines, known_items) else None

    def clicked(self, state: str, cards: tuple[Card, ...], lines: tuple[TextLine, ...],
                now: float) -> None:
        button = reroll_button(lines)
        if button is None or button[0] <= 0 or self.remaining <= 0:
            return
        self.remaining -= 1
        self.spell_used += state == "level_up"
        self.used_this_menu = True
        self.pending = button[0], _offer(cards), now
