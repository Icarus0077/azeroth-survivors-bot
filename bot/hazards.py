"""Detect red and orange ground warnings without chasing every fire spark."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import re

import cv2
import numpy as np
from PIL import Image

from bot.vision import TextLine


RETREAT_BELOW = .88
RESUME_AT = .95
RAPID_LOSS = .08


def rapid_loss(peak: float | None, health: float) -> bool:
    return peak is not None and peak - health >= RAPID_LOSS - 1e-9


@dataclass
class HealthWindow:
    """Keep the peak of the last two seconds, even across fast dodge frames."""
    readings: deque[tuple[float, float]] = field(default_factory=deque)

    def reset(self) -> None:
        self.readings.clear()

    def observe(self, now: float, health: float | None) -> float | None:
        while self.readings and now - self.readings[0][0] > 2:
            self.readings.popleft()
        if health is None:
            return None
        peak = max((value for _, value in self.readings), default=health)
        if rapid_loss(peak, health):
            # A single large hit must not retrigger on every following frame.
            self.reset()
        self.readings.append((now, health))
        return peak


def escape_reason(lines: tuple[TextLine, ...]) -> str | None:
    """Only use live banners and the current target portrait, never chat."""
    text = " ".join(line.text.casefold() for line in lines if .23 < line.x < .77 and .24 < line.y < .50)
    text = re.sub(r"[^a-z]+", " ", text)
    if "refuses to fall" in text:
        return "last_stand"
    if any(phrase in text for phrase in (
        "pack hunts you", "swarm surrounds you", "wall of foes closes in", "stampede charges through",
    )):
        return "swarm"
    if any(phrase in text for phrase in (
        "tether drains", "break the tether", "get away", "move away", "run away", "move out of",
    )):
        return "attack"
    if any(.18 < line.x < .36 and .075 < line.y < .14 and line.confidence >= .8
           and re.sub("[^a-z]", "", line.text.casefold()) == "longtoothrunner" for line in lines):
        return "runner"
    if " approaches " in f" {text} ":
        return "reinforcements"
    return None


def escape_warning(lines: tuple[TextLine, ...]) -> bool:
    return escape_reason(lines) is not None


@dataclass
class EscapeWindow:
    """Do not chase again on the first heal after a burst of melee damage."""
    until: float = float("-inf")
    runner_visible: bool = False
    direct_until: float = float("-inf")
    swarm_until: float = float("-inf")
    previous_health: float | None = None

    def damage(self, now: float, health: float | None, hit: bool) -> None:
        falling = health is not None and self.previous_health is not None and health < self.previous_health - .01
        self.previous_health = health
        if health is not None and (hit or health < RETREAT_BELOW):
            duration = 6 if health <= .55 else 4 if hit else 2.5
            self.until = max(self.until, now + duration)
            self.direct_until = max(self.direct_until, now + duration)
        if health is not None and now < self.swarm_until and (hit or falling):
            # A pack remains dangerous after its banner disappears. Keep
            # choosing a breakout path while it is still landing hits.
            self.swarm_until = max(self.swarm_until, now + 5)
            self.direct_until = max(self.direct_until, self.swarm_until)

    def close_enemy(self, now: float) -> None:
        self.until = max(self.until, now + 2.5)
        self.direct_until = max(self.direct_until, now + 1.5)

    def warning(self, now: float, reason: str | None) -> None:
        # A distant auto-target can remain selected while the player is safe.
        # Repeated close labels and damage keep the escape active independently.
        if reason == "swarm":
            self.swarm_until = now + 6
            self.direct_until = max(self.direct_until, self.swarm_until)
        if reason and not (reason == "runner" and self.runner_visible):
            duration = {"last_stand": 6, "runner": 3, "reinforcements": 3}.get(reason, 4)
            self.until = max(self.until, now + duration)
            self.direct_until = max(self.direct_until, now + (6 if reason == "last_stand" else 1.5))
        self.runner_visible = reason == "runner"

    def active(self, now: float) -> bool:
        return now < max(self.until, self.swarm_until)

    def surrounded(self, now: float) -> bool:
        return now < self.swarm_until

    def can_regroup(self, now: float, health: float | None) -> bool:
        """A healed player may curve toward nearby casts after a warning fades."""
        return health is not None and health >= RESUME_AT and self.direct_until <= now < self.until


@dataclass(frozen=True)
class OrangeHazard:
    risk: bool = False
    left: float = 0.0
    near_left: float = 0.0
    underfoot: float = 0.0
    right: float = 0.0
    near_right: float = 0.0
    ring: bool = False
    ahead_red: float = 0.0
    melee_side: str | None = None
    lanes: tuple[float, float, float] = (0., 0., 0.)

    @property
    def flanked(self) -> bool:
        return self.melee_side in ("both", "surrounded")

    @property
    def melee_ahead(self) -> bool:
        return self.melee_side in ("centre", "surrounded")

    def safer_turn(self) -> str:
        left_exposure = self.left + self.near_left * 1.5
        right_exposure = self.right + self.near_right * 1.5
        if abs(left_exposure - right_exposure) < .05 and self.melee_side in ("left", "right"):
            return "A" if self.melee_side == "right" else "D"
        return "A" if left_exposure < right_exposure else "D"


def _close_enemy_side(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> str | None:
    """Large scarlet world labels give a screen side, not a distance in metres."""
    # The 864 x 686 view excludes portraits, boss bar, minimap, chat and damage meter.
    ink = ((red > 170) & (green < 49) & (blue < 49)).astype(np.uint8)
    ink[:117] = ink[531:] = 0
    ink[:188, 700:] = 0
    rows = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 14), np.uint8))
    best, side = 0, None
    sides = set()
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(rows)[2][1:]:
        if not (20 <= h <= 62 and w >= max(96, 3 * h)):
            continue
        # Reject solid attacks, red beams and broad spell effects.
        letters = ink[y:y+h, x:x+w]
        if not .055 < letters.mean() < .48:
            continue
        if np.count_nonzero(cv2.connectedComponentsWithStats(letters)[2][1:, 3] >= h * .3) < 3:
            continue
        centre = x + w / 2
        location = "left" if centre < 380 else "right" if centre > 484 else "centre"
        sides.add(location)
        if w * h > best:
            best, side = w * h, location
    # A large label on one flank should not hide enemies on the other.
    # If the middle is occupied too, don't advertise it as an opening.
    if "left" in sides and "right" in sides:
        return "surrounded" if "centre" in sides else "both"
    return side


def detect_orange_hazard(image: Image.Image) -> OrangeHazard:
    """Look for filled attack areas and thin warning rings around the player."""
    rgb = cv2.resize(np.asarray(image.convert("RGB")), (864, 686), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue, saturation, value = cv2.split(hsv)
    red, green, blue = (rgb[:, :, i].astype(np.int16) for i in range(3))
    orange = ((hue <= 24) & (saturation > 95) & (value > 85)
              & (red > green * 1.1) & (green > blue * 1.28))
    red_warning = (((hue <= 9) | (hue >= 170)) & (saturation > 100) & (value > 65)
                   & (red > green * 1.3) & (red > blue * 1.3))
    ground = (orange | red_warning).astype(np.uint8)
    # Broad patches are ground attacks; smaller morphology keeps narrow ring outlines.
    broad = cv2.morphologyEx(ground, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    broad_red = cv2.morphologyEx(red_warning.astype(np.uint8), cv2.MORPH_OPEN,
                                 np.ones((7, 7), np.uint8))
    outline = cv2.morphologyEx(ground, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    height, width = broad.shape

    def fraction(mask: np.ndarray, x1: float, x2: float, y1: float, y2: float) -> float:
        patch = mask[round(height * y1):round(height * y2), round(width * x1):round(width * x2)]
        return float(patch.mean())

    left = fraction(broad, .20, .40, .42, .68)
    near_left = fraction(broad, .25, .43, .65, .82)
    underfoot = fraction(broad, .43, .57, .65, .82)
    # Read a red attack path before it reaches the player's feet. Orange here
    # also occurs on the Shaman's gear and totems, so do not project it ahead.
    ahead_red = fraction(broad_red, .43, .57, .53, .69)
    right = fraction(broad, .60, .80, .42, .68)
    near_right = fraction(broad, .57, .75, .65, .82)
    ring_left = fraction(outline, .33, .43, .78, .91)
    ring_right = fraction(outline, .57, .67, .78, .91)
    ring_bottom = fraction(outline, .43, .57, .85, .92)
    ring = min(ring_left, ring_right) >= .08 and ring_bottom >= .08
    if ring:
        # A ring around the feet is dangerous even when its centre is transparent.
        near_left = max(near_left, ring_left)
        near_right = max(near_right, ring_right)
        underfoot = max(underfoot, .35)
    # A red arc can be partially hidden by the pack ahead. Require a wide,
    # connected curve below the banner, excluding small sparks and narrow rays.
    arc = cv2.morphologyEx(red_warning[277:400,308:556].astype(np.uint8),
                           cv2.MORPH_OPEN, np.ones((4, 4), np.uint8))
    _, _, stats, centres = cv2.connectedComponentsWithStats(arc)
    arc_ahead = False
    for (_, _, span, depth, area), (x, _) in zip(stats[1:], centres[1:]):
        if span >= 40 and depth >= 28 and 400 <= area < .62 * span * depth:
            arc_ahead = True
            if x < arc.shape[1]/2:
                left = max(left, .5)
            else:
                right = max(right, .5)
    risk = (arc_ahead or underfoot >= .27 or near_left >= .55 or near_right >= .55
            or ahead_red >= .16
            or (underfoot >= .12 and max(near_left, near_right) >= .26)
            or (left >= .25 and near_left >= .08)
            or (right >= .25 and near_right >= .08))
    # Compare openings farther ahead than the ring at our feet. Bright spell
    # effects can obscure mobs, but never start an escape on their own.
    hot = ((red >= 175) & (green < red * 1.1) & (red > 1.45 * blue)
           & (green > blue * 1.05)).astype(np.uint8)
    hot = cv2.morphologyEx(hot, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    lanes = tuple(float(hot[240:380, x:y].mean()) for x, y in ((78, 282), (315, 549), (582, 786)))
    return OrangeHazard(risk, left, near_left, underfoot, right, near_right, ring, ahead_red,
                        _close_enemy_side(red, green, blue), lanes)
