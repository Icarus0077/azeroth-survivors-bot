"""Read the visible game state and level-up cards from screenshots."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import get_close_matches
import re

import numpy as np
from PIL import Image
from rapidocr import RapidOCR


@dataclass(frozen=True)
class TextLine:
    text: str
    x: float
    y: float
    confidence: float


@dataclass(frozen=True)
class Card:
    number: int
    name: str
    rarity: str
    is_new: bool
    x: float
    y: float


@dataclass(frozen=True)
class Observation:
    state: str
    lines: tuple[TextLine, ...]
    cards: tuple[Card, ...]
    health: float | None
    timer: str | None
    boss_active: bool


CARD_CENTERS = (0.175, 0.39, 0.61, 0.825)
RARITIES = ("COMMON", "UNCOMMON", "RARE", "EPIC", "LEGENDARY")
SKIP_CARD_TEXT = {"NEW", "NEW SPELL", "RANK 2", "RANK 3", "RANK 4", "RANK 5", *RARITIES}
SHAMAN_SPELLS = (
    "Healing Wave", "Earth Shock", "Chain Lightning", "Magma Totem", "Searing Totem",
    "Lightning Bolt", "Flame Shock", "Frost Shock", "Lightning Shield", "Stormstrike", "Fire Nova",
)


def canonical_spell(name: str) -> str:
    matches = get_close_matches(name.lower(), (spell.lower() for spell in SHAMAN_SPELLS), n=1, cutoff=0.78)
    return matches[0] if matches else name.lower().strip()


def health_fraction(image: Image.Image) -> float | None:
    """Measure the green upper-left HP fill, relative to the original HUD size."""
    rgb = np.asarray(image)
    h, w = rgb.shape[:2]
    y = round(h * 175 / 1371)
    x1, x2 = round(w * 136 / 1727), round(w * 306 / 1727)
    row = rgb[y, x1:x2]
    green = (row[:, 1] > 45) & (row[:, 1] > row[:, 0] * 1.45) & (row[:, 1] > row[:, 2] * 1.35)
    if not green.any():
        return None
    return float(green.sum() / len(green))


def boss_bar_visible(image: Image.Image) -> bool:
    rgb = np.asarray(image)
    height, width = rgb.shape[:2]
    row = rgb[round(height * 232 / 1371), round(width * 540 / 1727):round(width * 1190 / 1727)].astype(np.int16)
    red = (row[:, 0] > 110) & (row[:, 0] > row[:, 1] * 1.6) & (row[:, 0] > row[:, 2] * 1.5)
    return bool(red.sum() > width * 60 / 1727)


class Vision:
    def __init__(self) -> None:
        self.ocr = RapidOCR()
        self.ocr_scale = 0.75

    def observe(self, image: Image.Image) -> Observation:
        ocr_image = image.resize((round(image.width * self.ocr_scale),
                                  round(image.height * self.ocr_scale)), Image.Resampling.BILINEAR)
        result = self.ocr(np.asarray(ocr_image))
        w, h = ocr_image.size
        lines: list[TextLine] = []
        if result.txts is not None:
            for box, txt, score in zip(result.boxes, result.txts, result.scores):
                lines.append(TextLine(str(txt), float(np.mean(box[:, 0])) / w, float(np.mean(box[:, 1])) / h, float(score)))
        joined = " ".join(line.text.upper() for line in lines)
        headline = " ".join(line.text.upper() for line in lines if 0.25 < line.x < 0.75 and 0.1 < line.y < 0.37)
        menu_title = " ".join(line.text.upper() for line in lines if 0.3 < line.x < 0.7 and 0.17 < line.y < 0.31).replace("8", "S")
        menu_tabs = " ".join(line.text.upper() for line in lines if 0.2 < line.x < 0.7 and 0.245 < line.y < 0.30)
        if any(line.text.upper() == "CODEX" and line.x < 0.18 and line.y < 0.25 for line in lines):
            state = "occluded"
        elif "PRESS ESCAPE TO GO BACK" in joined and any(
            line.text.upper() == "BACK" and .4 < line.x < .6 and .5 < line.y < .7 for line in lines
        ):
            state = "pause_menu"
        elif any("ARMORY" in line.text.upper() and line.x < .25 and .17 < line.y < .28 for line in lines) and any(
            line.text.upper() == "COLLECTION" and .42 < line.x < .55 and .18 < line.y < .28 for line in lines
        ):
            state = "armory" if "LOG" in joined.replace("0", "O") else "armory_character"
        elif "AZEROTH" in menu_title and "SURVIVOR" in menu_title and all(
            term in menu_tabs for term in ("CHARACTER", "COLLECTION", "TALENTS")
        ):
            state = "main_menu"
        elif "LEVEL UP" in headline:
            state = "level_up"
        elif ((re.search(r"\bTREASURE\b", headline) and "CHOOSE A" in joined)
              or ("HOARD" in headline and "GUARDIAN SLAIN" in joined)):
            state = "treasure"
        elif re.search(r"\bVICTORY\b|\bZONE CLEARED\b|\bYOU WIN\b|\bRUN COMPLETE\b", headline):
            state = "victory"
        elif re.search(r"\bYOU HAVE FALLEN\b|\bDEFEAT\b|\bYOU DIED\b|\bGAME OVER\b|\bRUN FAILED\b|\bYOU HAVE BEEN DEFEATED\b", headline):
            state = "defeat"
        elif any("MOVE TO BEGIN" in line.text.upper() and 0.3 < line.x < 0.7 and 0.3 < line.y < 0.5 for line in lines):
            state = "ready"
        elif "END RUN" in joined and "OPTIONS" in joined:
            state = "menu"
        else:
            state = "playing"
        timer = next((line.text for line in lines if re.fullmatch(r"\d\d:\d\d", line.text.strip()) and line.y < 0.17), None)
        cards = self._cards(lines) if state in ("level_up", "treasure") else ()
        return Observation(state, tuple(lines), cards, health_fraction(image) if state == "playing" else None,
                           timer, boss_bar_visible(image) if state == "playing" else False)

    @staticmethod
    def _cards(lines: list[TextLine]) -> tuple[Card, ...]:
        cards: list[Card] = []
        rarity_lines = sorted((line for line in lines if line.text.upper() in RARITIES and 0.47 < line.y < 0.56), key=lambda line: line.x)
        for number, rarity_line in enumerate(rarity_lines, 1):
            column = [line for line in lines if abs(line.x - rarity_line.x) < 0.10]
            names = [line for line in column if rarity_line.y + 0.009 < line.y < rarity_line.y + 0.038
                     and line.text.upper() not in SKIP_CARD_TEXT and len(line.text) > 3]
            name_line = min(names, key=lambda line: abs(line.y - rarity_line.y - 0.021)) if names else None
            name = name_line.text if name_line else "UNKNOWN"
            is_new = any(line.text.lower() == "new spell" and rarity_line.y < line.y < rarity_line.y + 0.065 for line in column)
            cards.append(Card(number, name, rarity_line.text.upper(), is_new,
                              rarity_line.x, name_line.y if name_line else rarity_line.y + 0.021))
        return tuple(cards)


def choose_card(cards: tuple[Card, ...], health: float | None, known_spells: set[str] | None = None) -> Card:
    """Favor Shaman damage, a heal, and upgrades; keep a deterministic fallback."""
    priorities = {
        "healing wave": 24,
        "earth shock": 23,
        "chain lightning": 22,
        "magma totem": 20,
        "searing totem": 19,
        "lightning bolt": 18,
    }
    rarity_points = {"UNKNOWN": 0, "COMMON": 0, "UNCOMMON": 4, "RARE": 8, "EPIC": 13, "LEGENDARY": 20}

    def score(card: Card) -> float:
        name = canonical_spell(card.name)
        points = priorities.get(name, 5) + rarity_points.get(card.rarity, 0)
        if name == "healing wave" and known_spells is not None and name not in known_spells:
            points += 8
        if name == "healing wave" and health is not None and health < 0.7:
            points += 10
        if card.is_new:
            points -= 3
        if name == "unknown":
            points -= 20
        return points

    return max(cards, key=score)


def choose_treasure(cards: tuple[Card, ...], lines: tuple[TextLine, ...]) -> Card:
    """Favor Legendary loot, then health, damage and critical strike bonuses."""
    rarity_points = {"UNKNOWN": 0, "COMMON": 1, "UNCOMMON": 4, "RARE": 8, "EPIC": 13, "LEGENDARY": 20}

    def score(card: Card) -> float:
        column = " ".join(line.text.lower() for line in lines if abs(line.x - card.x) < 0.11 and 0.55 < line.y < 0.75)
        points = float(rarity_points.get(card.rarity, 0))
        found: set[str] = set()
        for amount, effect in re.findall(r"\+(\d+(?:[.,]\d+)?)\s*%\s*([^+]+)", column):
            value = min(float(amount.replace(",", ".")), 100.0)
            if "critical strike" in effect or re.search(r"\bcrit\b", effect):
                points += min(value * 2.5, 25)
                found.add("crit")
            elif "max health" in effect or "maximum health" in effect:
                points += min(value * .85, 30)
                found.add("health")
            elif "damage reduction" in effect:
                points += min(value * .5, 15)
                found.add("defense")
            elif "damage" in effect:
                points += min(value * .8, 35)
                found.add("damage")
        if "max health" in column and "health" not in found:
            points += 14
        if ("critical strike" in column or re.search(r"\bcrit\b", column)) and "crit" not in found:
            points += 14
        if "damage reduction" in column and "defense" not in found:
            points += 5
        other_damage = column.replace("damage reduction", "").replace("damage taken", "")
        if "damage" in other_damage and "damage" not in found and "heals you" not in column:
            points += 12
        if "empowers" in column:
            points += 12
        if "heals you" in column:
            points += 10
        if "each kill heals" in column:
            points += 7
        if "return to life" in column:
            points += 10
        if "critical hits" in column and ("burn" in column or "bleed" in column):
            points += 6
        if "area of effect" in column:
            points += 8
        if "cooldown" in column:
            points += 8
        if "replaces" in column:
            points -= 10
        if card.name == "UNKNOWN":
            points -= 20
        return points

    legendary = [card for card in cards if card.rarity == "LEGENDARY" and card.name != "UNKNOWN"]
    return max(legendary or cards, key=score)
