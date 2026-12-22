"""Read the Shaman's Armory grid and find newly collected gear upgrades."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from bot.vision import TextLine


SLOTS = ("head", "shoulder", "chest", "waist", "legs", "feet", "wrist", "hands", "main_hand", "off_hand")
RARITIES = ("COMMON", "UNCOMMON", "RARE", "EPIC", "PVP", "TIER_0_5", "LEGENDARY")
GRID_X = (690, 748, 807, 865, 924, 983, 1040, 1098, 1156, 1215)
GRID_Y = (470, 527, 585, 644, 704, 763, 824)
EQUIPMENT_Y = {"head": .429, "shoulder": .467, "chest": .505, "hands": .543, "wrist": .581,
               "waist": .619, "legs": .657, "feet": .695, "main_hand": .733, "off_hand": .771}


@dataclass(frozen=True)
class GearCell:
    slot: str
    rarity: str
    rank: int
    x: int
    y: int
    owned: bool
    equipped: bool


def equipped_row(scores: list[int]) -> int | None:
    """Use the strongest badge in a slot; small badges can be anti-aliased."""
    ranking = sorted(range(len(scores)), key=lambda row: scores[row], reverse=True)
    best, second = ranking[:2]
    return best if scores[best] >= 3 and scores[best] >= scores[second] + 2 else None


def scan_grid(image: Image.Image) -> tuple[GearCell, ...]:
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    sx, sy = width / 1727, height / 1371
    cells: list[GearCell] = []
    badge_scores: list[list[int]] = []
    for row, y_ref in enumerate(GRID_Y):
        row_scores: list[int] = []
        for column, x_ref in enumerate(GRID_X):
            x, y = round(x_ref * sx), round(y_ref * sy)
            core = rgb[y-round(14*sy):y+round(14*sy), x-round(14*sx):x+round(14*sx)]
            brightness = float(np.mean(np.max(core, axis=2)))
            badge = rgb[y-round(32*sy):y-round(12*sy), x+round(12*sx):x+round(33*sx)]
            red, green, blue = (badge[:, :, channel].astype(np.int16) for channel in range(3))
            yellow = int(np.sum((red > 130) & (green > 90) & (blue < 80)))
            row_scores.append(yellow)
            cells.append(GearCell(SLOTS[column], RARITIES[row], row, x, y,
                                  brightness > 50, False))
        badge_scores.append(row_scores)
    for column in range(len(SLOTS)):
        row = equipped_row([badge_scores[index][column] for index in range(len(RARITIES))])
        if row is not None:
            index = row * len(SLOTS) + column
            cells[index] = replace(cells[index], equipped=True)
    return tuple(cells)


def candidate_upgrades(cells: tuple[GearCell, ...]) -> dict[str, tuple[GearCell | None, tuple[GearCell, ...]]]:
    result: dict[str, tuple[GearCell | None, tuple[GearCell, ...]]] = {}
    for slot in SLOTS:
        options = [cell for cell in cells if cell.slot == slot and cell.owned]
        equipped = next((cell for cell in options if cell.equipped), None)
        better = tuple(cell for cell in options if equipped is None or cell.rank > equipped.rank)
        if better:
            result[slot] = (equipped, better)
    return result


def equipped_names(lines: tuple[TextLine, ...]) -> dict[str, str]:
    result: dict[str, str] = {}
    for slot, y in EQUIPMENT_Y.items():
        names = [line for line in lines if .08 < line.x < .23 and abs(line.y - y) < .014
                 and len(line.text) > 4 and not line.text.isupper()]
        if names:
            result[slot] = min(names, key=lambda line: abs(line.y - y)).text
    return result


def choose_upgrades(cells: tuple[GearCell, ...], names: dict[str, str]) -> tuple[GearCell, ...]:
    """Equip higher tiers while protecting an active four-piece Earthfury set."""
    possible = candidate_upgrades(cells)
    earthfury_count = sum(name.lower().startswith("earthfury") for name in names.values())
    choices: list[GearCell] = []
    for slot in SLOTS:
        if slot not in possible:
            continue
        _, candidates = possible[slot]
        current_earthfury = names.get(slot, "").lower().startswith("earthfury")
        eligible = [cell for cell in candidates if cell.rarity == "LEGENDARY" or
                    not (current_earthfury and earthfury_count == 4)]
        if not eligible:
            continue
        selected = max(eligible, key=lambda cell: cell.rank)
        choices.append(selected)
        if current_earthfury:
            earthfury_count -= 1
    return tuple(sorted(choices, key=lambda cell: cell.rarity != "LEGENDARY"))
