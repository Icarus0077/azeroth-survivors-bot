"""Read the visible game state and level-up cards from screenshots."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import get_close_matches
import re
from typing import NamedTuple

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
    priority_name: str | None = None
    gold: int | None = None
    cache_cost: int | None = None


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


def hud_health_fraction(image: Image.Image) -> float | None:
    """Read the green health bar beside the portrait, above the blue mana bar.

    The purple current/max counter at the bottom of the screen is experience,
    not health. A visible blue mana bar guards against dimmed choice overlays.
    """
    # The portrait can resize mid-run. At 1727 px we have seen the bars
    # span both 115..264 and 136..311. A fixed crop reads grass as HP.
    width, height = image.size
    sx, sy = width / 1727, height / 1371
    x0, y0 = round(95 * sx), round(172 * sy)
    hud = np.asarray(image.crop((x0, y0, round(345 * sx), round(194 * sy))).convert("RGB"))
    health_rows = hud[:round(179 * sy) - y0]
    mana_rows = hud[round(190 * sy) - y0:]
    if health_rows.size == 0 or mana_rows.size == 0:
        return None
    blue = ((mana_rows[:, :, 2] > 55) &
            (mana_rows[:, :, 2] > mana_rows[:, :, 0] * 1.3) &
            (mana_rows[:, :, 2] > mana_rows[:, :, 1] * 1.3))
    # Locate a continuous mana strip. Never normalize health against a
    # partially obscured strip or blue scenery beyond the portrait.
    edges = np.flatnonzero(np.diff(np.r_[False, blue.mean(axis=0) > .5, False]))
    spans = [(left, right) for left, right in edges.reshape(-1, 2)
             if left > 0 and right < hud.shape[1]
             and 1.15 * (x0 + left) <= right - left <= 1.4 * (x0 + left)]
    if len(spans) != 1:
        return None
    left, right = spans[0]
    rim = round(2 * sx)  # Darkened corners on the green bar.
    health_rows = health_rows[:, left + rim:right - rim]
    green = ((health_rows[:, :, 1] > 55) &
             (health_rows[:, :, 1] > health_rows[:, :, 0] * 1.3) &
             (health_rows[:, :, 1] > health_rows[:, :, 2] * 1.3))
    return float(np.median(green.mean(axis=1)))


def boss_bar_visible(image: Image.Image) -> bool:
    rgb = np.asarray(image)
    height, width = rgb.shape[:2]
    row = rgb[round(height * 232 / 1371), round(width * 540 / 1727):round(width * 1190 / 1727)].astype(np.int16)
    red = (row[:, 0] > 110) & (row[:, 0] > row[:, 1] * 1.6) & (row[:, 0] > row[:, 2] * 1.5)
    return bool(red.sum() > width * 60 / 1727)


def priority_foe_name(lines: tuple[TextLine, ...]) -> str | None:
    """Read the name printed just above the elite or boss health bar."""
    candidates = [line for line in lines if .35 < line.x < .65 and .142 < line.y < .165
                  and re.search(r"[a-zA-Z]{3}", line.text)]
    return max(candidates, key=lambda line: line.confidence).text.strip() if candidates else None


def movement_in_chat(lines: tuple[TextLine, ...]) -> bool:
    """Only cancel an open Say input containing the bot's movement keys."""
    return any(line.x < .42 and .89 < line.y < .96
               and re.fullmatch(r"say\s*:\s*[wasd]{2,}", line.text.strip(), re.IGNORECASE)
               for line in lines)


def survived_timer(lines: tuple[TextLine, ...]) -> str | None:
    """Use the result's Survived row when the HUD clock has disappeared."""
    for label in lines:
        if label.text.strip().casefold() == "survived" and .35 < label.x < .52:
            return next((line.text.strip() for line in lines
                         if .52 < line.x < .65 and abs(line.y-label.y) < .012
                         and re.fullmatch(r"[0-9]{2}:[0-5][0-9]", line.text.strip())), None)
    return None


def hud_cache_budget(lines: tuple[TextLine, ...]) -> tuple[int | None, int | None]:
    """Read wallet Gold and the price beside Cache from the upper-right HUD."""
    hud = " ".join(line.text for line in lines if .65 < line.x < .9 and .07 < line.y < .14)

    def amount(label: str) -> int | None:
        match = re.search(rf"\b{label}\s*[:.]?\s*([0-9o][0-9o.,]*)", hud, re.IGNORECASE)
        if not match:
            return None
        digits = re.sub(r"\D", "", match.group(1).replace("o", "0").replace("O", "0"))
        return int(digits) if digits else None

    return amount("gold"), amount("cache")


class Vision:
    def __init__(self) -> None:
        self.ocr = RapidOCR()
        self.ocr_scale = 0.75

    def _alert_row(self, rgb: np.ndarray, x: float, y: float) -> TextLine | None:
        # RapidOCR keeps these switches across calls. Restore them even
        # after an error so the next full screen still detects text boxes.
        det, cls = self.ocr.use_det, self.ocr.use_cls
        try:
            row = self.ocr(rgb, use_det=False, use_cls=False)
        finally:
            self.ocr.use_det, self.ocr.use_cls = det, cls
        if row.txts and row.scores[0] >= .80:
            return TextLine(str(row.txts[0]), x, y, float(row.scores[0]))
        return None

    def alert_lines(self, image: Image.Image) -> tuple[TextLine, ...]:
        """Check live banners and the enemy portrait before the slower full screen."""
        w, h = image.size
        lines = []
        for y in (.347, .370):
            crop = image.crop((round(.34*w), round((y-.014)*h),
                               round(.66*w), round((y+.014)*h)))
            rgb = np.asarray(crop.convert("RGB"))
            r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
            # Pale lettering, not the similarly coloured chat history or
            # yellow damage numbers. Avoid invoking recognition on empty rows.
            ink = ((r >= 190) & (g >= 150) & (b >= 115)
                   & (r > g+8) & (r < g+46) & (g > b+10) & (g < b+54))
            if ink.mean() < .006:
                continue
            row = self._alert_row(rgb, .5, y)
            if row:
                lines.append(row)
        # The target name sits on a red strip, separate from the boss bar.
        # A Runner can be selected during a simultaneous boss warning.
        portrait = np.asarray(image.crop((round(.221*w), round(.101*h),
                                          round(.328*w), round(.122*h))).convert("RGB"))
        r, g, b = portrait.astype(np.int16).transpose(2, 0, 1)
        if ((r > 95) & (r > 2*g) & (r > 2*b)).mean() > .15:
            row = self._alert_row(portrait, .275, .111)
            if row:
                lines.append(row)
        return tuple(lines)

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
        sidebar = {line.text.strip().upper() for line in lines if line.x < .18 and line.y < .25}
        if "CODEX" in sidebar or ("ODEX" in sidebar and "NIEUWE CHAT" in sidebar):
            state = "occluded"
        elif "PRESS ESCAPE TO RESUME" in joined or (
            "END RUN" in joined and any(line.text.strip().upper() == "RESUME" and
                                        .4 < line.x < .6 and .45 < line.y < .65 for line in lines)
        ):
            state = "pause_menu"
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
        elif ((re.search(r"\bTREASURE\b", headline)
               and ("CHOOSE A" in joined or "BATTLEGROUND CACHE" in headline))
              or ("HOARD" in headline and "GUARDIAN SLAIN" in joined)):
            state = "treasure"
        elif re.search(r"\bVICTORY\b|\bZONE CLEARED\b|\bYOU WIN\b|\bRUN COMPLETE\b", headline):
            state = "victory"
        elif "LEFT THE RU" in headline:
            state = "left_run"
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
        active = boss_bar_visible(image) if state == "playing" else False
        lines_tuple = tuple(lines)
        if state == "level_up":
            for card in cards:
                if card.is_new:
                    continue
                name = canonical_spell(card.name)
                column = _card_text(card, lines_tuple)
                if name == "healing wave" and not _changes(column):
                    lines_tuple += self._read_bonus(image, card)
                elif name in TOTEM_SPELLS:
                    changes = _changes(column)
                    missing_targets = not _extra_targets(column) and (not changes or "target" in column)
                    missing_area = "area" in column and not any(
                        re.match(r"area\b", effect) for _, effect in changes)
                    # The second line of a two-stat card can disappear in
                    # the full-screen read even when the first is perfect.
                    parsed = len(changes) + bool(_extra_targets(column))
                    partial = (parsed < 2 and (card.rarity == "LEGENDARY"
                               or len(re.findall(r"[+＋−–-]", column)) > parsed))
                    if missing_targets or missing_area or partial:
                        lines_tuple += self._read_bonus(image, card, totem_column=column)
        if state in ("defeat", "victory"):
            timer = survived_timer(lines_tuple) or timer
        health = hud_health_fraction(image) if state == "playing" else None
        gold, cache_cost = hud_cache_budget(lines_tuple) if state in ("playing", "ready") else (None, None)
        return Observation(state, lines_tuple, cards, health,
                           timer, active, priority_foe_name(lines_tuple) if active else None,
                           gold, cache_cost)

    def _read_bonus(self, image: Image.Image, card: Card, *,
                    totem_column: str | None = None) -> tuple[TextLine, ...]:
        """Retry an unreadable modifier on its own card at native resolution."""
        w, h = image.size
        x, y = round((card.x - .092) * w), round(.574 * h)
        region = image.crop((x, y, round((card.x + .092) * w), round(.653 * h)))
        pixels = np.asarray(region)
        if totem_column is not None:
            # Both the green signed number and the white stat are bright
            # in this channel. Preserve the thin minus on the lower row.
            ink = (pixels[:, :, 1:2] > 85).astype(np.uint8) * 255
            pixels = np.repeat(ink, 3, axis=2)
        def relevant(text: str) -> bool:
            if totem_column is not None:
                # The other line on a two-bonus card may already be readable.
                if _extra_targets(text):
                    return not _extra_targets(totem_column)
                return any(new > 0 and not old for new, old in zip(
                    _totem_gains(text), _totem_gains(totem_column)))
            return any(effect.startswith(("cooldown", "healing")) for _, effect in _changes(text))

        # Thresholding sometimes erases a thin minus or the word cooldown.
        # On ranked cards try the original colours if the mask yielded nothing.
        # Stop on the first useful read so a bonus is never counted twice.
        attempts = [pixels]
        if totem_column is not None and _rank(totem_column):
            attempts.append(np.asarray(region))
        for attempt in attempts:
            result = self.ocr(attempt)
            if result.txts is None:
                continue
            found = tuple(TextLine(str(text), (x + float(np.mean(box[:, 0]))) / w,
                                   (y + float(np.mean(box[:, 1]))) / h, float(score))
                          for box, text, score in zip(result.boxes, result.txts, result.scores)
                          if score >= .8 and relevant(str(text).lower()))
            if found:
                return found
        return ()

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


# The game uses a minus sign for faster spells. OCR sometimes drops the
# arrow between two signed values, e.g. "+67%  +85% area of effect".
_PERCENT = r"([+-]\s*\d+(?:[.,]\d+)?)\s*%"
_STAT = re.compile(rf"(?:{_PERCENT}\s*(?:»|›|→|>>|->|=>|>)?\s*)?{_PERCENT}\s*([^+-]+)")


def _card_text(card: Card, lines: tuple[TextLine, ...]) -> str:
    return " ".join(line.text.lower() for line in lines
                    if abs(line.x - card.x) < .105 and .55 < line.y < .75)


def _changes(column: str) -> list[tuple[float, str]]:
    """Signed percentage-point changes for new bonuses and upgrades."""
    def number(text: str) -> float:
        return float("".join(text.split()).replace(",", ".")) if text else 0.0

    column = column.replace("−", "-").replace("–", "-")
    return [(number(amount) - number(before), effect.strip())
            for before, amount, effect in _STAT.findall(column)]


def _spell_bonus_score(changes: list[tuple[float, str]]) -> float:
    """Score only explicit bonuses, not a spell's base duration or cast time."""
    points = 0.0
    for change, effect in changes:
        if effect.startswith("cooldown reduction"):
            points += min(52, max(-52, change * 4))
        elif effect.startswith("cooldown"):
            points += min(52, max(-52, -change * 4))
        elif re.match(r"area\b", effect):
            points += min(45, max(-45, change * 1.4))
        elif re.match(r"(?:(?:spell|totem|effect|buff)s?\s+)?duration\b", effect):
            points += min(45, max(-45, change * 1.25))
    return points


def _extra_targets(column: str) -> int:
    """Count explicit extra targets, never targets in a spell's base description."""
    return sum(int(amount) for amount in re.findall(
        r"(?<!\w)[+＋]\s*(\d+)\s*(?:(?:additional|extra)\s+)?targets?\b", column))


def _extra_target_score(column: str) -> float:
    return min(120, _extra_targets(column) * 50)


def _area_gain(column: str) -> float:
    """Use the signed improvement on this card, not the resulting total."""
    return max((gain for gain, effect in _changes(column)
                if gain > 0 and re.match(r"area\b", effect)), default=0.0)


def _level_up_stat_score(changes: list[tuple[float, str]]) -> float:
    """Reward signed damage, healing, health and crit upgrades on spell cards."""
    points = 0.0
    for change, effect in changes:
        gain = max(0.0, change)
        if "critical strike" in effect or re.search(r"\bcrit\b", effect):
            points += min(25, gain * 2.5)
        elif "max health" in effect or "maximum health" in effect:
            points += min(30, gain * .85)
        elif "damage reduction" in effect:
            points += min(15, gain * .5)
        elif "damage" in effect and "damage taken" not in effect:
            points += min(35, gain * .7)
        elif "healing" in effect:
            points += min(25, gain * 1.3)
    return points


PREFERRED_SPELLS = ("healing wave", "magma totem", "frost shock", "searing totem")
TOTEM_SPELLS = {"magma totem", "searing totem"}


def _cooldown_gain(changes: list[tuple[float, str]]) -> float:
    return sum(max(0, change if effect.startswith("cooldown reduction") else -change)
               for change, effect in changes if effect.startswith("cooldown"))


def _duration_gain(changes: list[tuple[float, str]]) -> float:
    return sum(max(0, change) for change, effect in changes if re.match(
        r"(?:(?:spell|totem|effect|buff)s?\s+)?duration\b", effect))


def _rank(column: str) -> int | None:
    match = re.search(r"\brank\s+(\d+)\b", column)
    return int(match.group(1)) if match else None


class TotemGains(NamedTuple):
    targets: int
    area: float
    cooldown: float
    duration: float
    damage: float


def _totem_gains(column: str) -> TotemGains:
    changes = _changes(column)
    damage = sum(max(0, change) for change, effect in changes
                 if re.match(r"damage\b(?! taken| reduction)", effect))
    return TotemGains(_extra_targets(column), _area_gain(column),
                      _cooldown_gain(changes), _duration_gain(changes), damage)


def spell_details(card: Card, lines: tuple[TextLine, ...]) -> dict:
    column = _card_text(card, lines)
    totem = canonical_spell(card.name) in TOTEM_SPELLS
    gains = _totem_gains(column) if totem else TotemGains(0, 0, 0, 0, 0)
    return dict(rank_before=_rank(column), totem_extra_targets=gains.targets,
                totem_area_gain=gains.area, totem_cooldown_gain=gains.cooldown,
                totem_duration_gain=gains.duration, totem_damage_gain=gains.damage)


def totem_extra_targets(card: Card, lines: tuple[TextLine, ...]) -> int:
    if canonical_spell(card.name) not in TOTEM_SPELLS:
        return 0
    return _extra_targets(_card_text(card, lines))


def totem_area_gain(card: Card, lines: tuple[TextLine, ...]) -> float:
    if canonical_spell(card.name) not in TOTEM_SPELLS:
        return 0.0
    return _area_gain(_card_text(card, lines))


def choose_card(cards: tuple[Card, ...], health: float | None, known_spells: set[str] | None = None,
                lines: tuple[TextLine, ...] = (), game_seconds: int | None = None,
                needs_totems: bool = False) -> Card:
    """Learn the requested spells first, then weigh rarity and useful upgrades."""
    priorities = {
        "magma totem": 36,
        "healing wave": 35,
        "frost shock": 26,
        "searing totem": 20,
        "earth shock": 18,
        "chain lightning": 17,
        "lightning bolt": 16,
    }
    rarity_points = {"UNKNOWN": 0, "COMMON": 0, "UNCOMMON": 4, "RARE": 8, "EPIC": 13, "LEGENDARY": 20}

    def totem_growth(card: Card, changes: list[tuple[float, str]] | None = None) -> float:
        # Totems cast automatically. Faster casts increase placements during
        # a run; longer duration keeps more on the field as waves grow.
        if ((not needs_totems and (game_seconds is None or game_seconds < 240)) or
                (health is not None and health < .55) or
                canonical_spell(card.name) not in TOTEM_SPELLS):
            return 0
        if changes is None:
            changes = _changes(_card_text(card, lines))
        cooldown = _cooldown_gain(changes)
        duration = _duration_gain(changes)
        stage = min(3, max(1, (game_seconds or 0) // 240))
        return min(65, stage * (2 * cooldown + .5 * duration)
                   + (min(40, 4 * cooldown) if needs_totems else 0))

    def score(card: Card, include_rarity: bool = True) -> float:
        name = canonical_spell(card.name)
        points = priorities.get(name, 5)
        if include_rarity:
            points += rarity_points.get(card.rarity, 0)
        column = _card_text(card, lines)
        changes = _changes(column)
        points += _extra_target_score(column)
        points += _spell_bonus_score(changes)
        points += _level_up_stat_score(changes)
        points += totem_growth(card, changes)
        if name == "healing wave" and known_spells is not None and name not in known_spells:
            points += 8
        if card.is_new:
            points -= 3
        if name == "unknown":
            points -= 20
        return points

    preferred = set(PREFERRED_SPELLS)
    if any(canonical_spell(card.name) in preferred for card in cards):
        cards = tuple(card for card in cards if canonical_spell(card.name) != "lightning bolt")
    missing = preferred - (known_spells or set())
    # A NEW SPELL label is direct evidence even if earlier OCR marked it learned.
    missing.update(canonical_spell(card.name) for card in cards
                   if card.is_new and canonical_spell(card.name) in preferred)
    new_preferred = [card for card in cards if card.is_new
                     and canonical_spell(card.name) in missing]
    if new_preferred:
        # Learn the requested build before repeatedly raising an existing
        # Healing Wave rank. An urgent healing card can still save a low-HP
        # run when its cooldown is visibly shorter.
        new_healing = [card for card in new_preferred
                       if canonical_spell(card.name) == "healing wave"]
        if new_healing:
            return max(new_healing, key=score)
        healing = [card for card in cards if canonical_spell(card.name) == "healing wave"]
        if healing and health is not None and (
                health < .4 or (health < .55 and any(
                    _cooldown_gain(_changes(_card_text(card, lines))) > 0 for card in healing))):
            return max(healing, key=score)
        return min(new_preferred, key=lambda card: PREFERRED_SPELLS.index(canonical_spell(card.name)))
    # Compare visible totem upgrades before ordinary spell damage and
    # rarity. A signed duration/damage bonus on a ranked totem is useful
    # from the opening wave, even without a cooldown or extra target.
    upgrades = []
    for card in cards:
        if canonical_spell(card.name) in TOTEM_SPELLS:
            column = _card_text(card, lines)
            gains = _totem_gains(column)
            if any(gains[:3]) or (_rank(column) and any(gains)):
                upgrades.append((gains, card))

    # Healing cooldowns and emergency healing still matter at high rank.
    healing = [card for card in cards if canonical_spell(card.name) == "healing wave"]
    if healing:
        chosen_heal = max(healing, key=lambda c: (_cooldown_gain(_changes(_card_text(c, lines))), score(c)))
        column = _card_text(chosen_heal, lines)
        changes = _changes(column)
        if _cooldown_gain(changes) or (health is not None and health < .90):
            return chosen_heal
        # A healthy Shaman with Healing Wave established needs crowd
        # coverage. Don't buy every minor +healing while both totems lag.
        heal_rank = _rank(column)
        if ((heal_rank and heal_rank < 7) or
                any(gain > 0 and "healing" in effect for gain, effect in changes)):
            if health is None or not heal_rank or heal_rank < 3:
                return chosen_heal
            upgrades = [(gains, card) for gains, card in upgrades if any(gains[:3])
                        or (_rank(_card_text(card, lines)) or heal_rank) < heal_rank]
            if not upgrades:
                return chosen_heal
    if upgrades:
        # Build Magma through rank five before pushing Searing further ahead.
        # Preserve targets, area and an actual cooldown cut over plain damage.
        searing_rank = max((_rank(_card_text(card, lines)) or 0 for _, card in upgrades
                            if canonical_spell(card.name) == "searing totem"), default=0)

        def upgrade_key(pair: tuple[TotemGains, Card]) -> tuple:
            gains, card = pair
            rank = _rank(_card_text(card, lines)) or 0
            early_magma = (canonical_spell(card.name) == "magma totem"
                           and 0 < rank < 5 and rank <= searing_rank)
            return (gains.targets, gains.area, gains.cooldown > 0, early_magma,
                    gains.cooldown, gains.duration, gains.damage, score(card, include_rarity=False))

        return max(upgrades, key=upgrade_key)[1]
    if missing:
        # Keep free spell slots for the requested build when no requested new spell appears.
        existing = [card for card in cards if not card.is_new and card.name != "UNKNOWN"]
        return max(existing or cards, key=lambda card: score(card, include_rarity=False))
    legendary = [card for card in cards if card.rarity == "LEGENDARY" and card.name != "UNKNOWN"]
    if legendary:
        best_legendary = max(legendary, key=score)
        growing_totems = [card for card in cards if totem_growth(card) > 0]
        if growing_totems:
            best_totem = max(growing_totems, key=score)
            if score(best_totem) >= score(best_legendary) + 8:
                return best_totem
        return best_legendary
    return max(cards, key=score)


PREFERRED_JEWELRY = {
    "amulet of the ancients": 140,
    "the eye of hakkar": 75,
    "master dragonslayer's ring": 85,
    "quick strike ring": 80,
    "blooddrinker's band": 50,
    "blackhand's breadth": 80,
    "star of mystaria": 70,
    "talisman of ephemeral power": 70,
}


def preferred_jewelry(card: Card, lines: tuple[TextLine, ...] = ()) -> str | None:
    """Map the shortened names printed on treasure cards to desired items."""
    name = card.name.casefold().replace("’", "'")
    if "amulet of the ancients" in name or (
        name.startswith("amulet of the") and card.rarity == "LEGENDARY"
        and "magma totem" in _card_text(card, lines)
    ):
        return "amulet of the ancients"
    if "eye of hakkar" in name:
        return "the eye of hakkar"
    if name.startswith("master dragonslayer"):
        return "master dragonslayer's ring"
    if name.startswith("quick strike"):
        return "quick strike ring"
    if name.startswith("blooddrinker"):
        return "blooddrinker's band"
    if name.startswith("blackhand"):
        return "blackhand's breadth"
    if name.startswith("star of mystaria"):
        return "star of mystaria"
    if name.startswith("talisman of ephem"):
        return "talisman of ephemeral power"
    return None


def choose_treasure(cards: tuple[Card, ...], lines: tuple[TextLine, ...],
                    known_items: set[str] | None = None) -> Card:
    """Choose requested jewelry first, then other Legendary and stat upgrades."""
    known_items = known_items or set()
    rarity_points = {"UNKNOWN": 0, "COMMON": 1, "UNCOMMON": 4, "RARE": 8, "EPIC": 13, "LEGENDARY": 20}

    def score(card: Card) -> float:
        column = _card_text(card, lines)
        changes = _changes(column)
        points = rarity_points.get(card.rarity, 0) + _spell_bonus_score(changes) + _extra_target_score(column)
        found: set[str] = set()
        for change, effect in changes:
            value = min(100.0, max(0.0, change))
            if "critical strike" in effect or re.search(r"\bcrit\b", effect):
                points += min(value * 2.5, 25)
                found.add("crit")
            elif "max health" in effect or "maximum health" in effect:
                points += min(value * .85, 30)
                found.add("health")
            elif "damage reduction" in effect:
                points += min(value * .5, 15)
                found.add("defense")
            elif "damage" in effect and "damage taken" not in effect:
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
        if "replaces" in column:
            points -= 10
        if card.name == "UNKNOWN":
            points -= 20
        return points

    identified = [(card, preferred_jewelry(card, lines)) for card in cards]
    quick_available = any(item == "quick strike ring" for _, item in identified)

    def allowed(item: str | None) -> bool:
        # These are temporary replacements, not additional jewelry slots.
        if item == "blooddrinker's band":
            return "quick strike ring" not in known_items and not quick_available
        if item == "the eye of hakkar":
            return "amulet of the ancients" not in known_items
        if item == "star of mystaria" and "talisman of ephemeral power" in known_items:
            return False
        if item == "talisman of ephemeral power" and "star of mystaria" in known_items:
            return False
        return True

    # A weaker repeat of a ring or trinket already picked this run should not
    # displace a different useful item merely because its name is a favorite.
    preferred = [(card, item) for card, item in identified
                 if item and allowed(item) and
                 (item not in known_items or card.rarity in ("EPIC", "LEGENDARY"))]
    if preferred:
        return max(preferred, key=lambda pair: (
            PREFERRED_JEWELRY[pair[1]] + (20 if pair[1] not in known_items else 0)
            + score(pair[0])
        ))[0]
    remaining = [card for card, item in identified if allowed(item)] or list(cards)
    # Avoid giving up an existing item for an unrequested swap when a
    # separate slot is still open. Explicit favorites above keep priority.
    if any(re.search(r"takes a (?:ring|trinket|amulet) slot", _card_text(c, lines)) for c in remaining):
        remaining = [c for c in remaining if "replaces" not in _card_text(c, lines)] or remaining
    legendary = [card for card in remaining if card.rarity == "LEGENDARY" and card.name != "UNKNOWN"]
    return max(legendary or remaining, key=score)
