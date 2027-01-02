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


def runner_portrait(lines: tuple[TextLine, ...]) -> bool:
    return any(.18 < line.x < .36 and .075 < line.y < .14 and line.confidence >= .8
               and re.sub("[^a-z]", "", line.text.casefold()) == "longtoothrunner"
               for line in lines)


def escape_reason(lines: tuple[TextLine, ...]) -> str | None:
    """Only use live banners and the current target portrait, never chat."""
    text = " ".join(line.text.casefold() for line in lines if .23 < line.x < .77 and .24 < line.y < .50)
    text = re.sub(r"[^a-z]+", " ", text)
    if "refuses to fall" in text:
        return "last_stand"
    # Quick OCR can join two words or split them over the two warning rows.
    compact = text.replace(" ", "")
    if any(phrase in compact for phrase in (
        "packhuntsyou", "swarmsurroundsyou", "walloffoesclosesin", "stampedechargesthrough",
    )):
        return "swarm"
    if any(phrase in text for phrase in (
        "tether drains", "break the tether", "get away", "move away", "run away", "move out of",
    )):
        return "attack"
    if " approaches " in f" {text} ":
        return "reinforcements"
    if runner_portrait(lines):
        return "runner"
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
    last_drop: tuple[float, float] | None = None
    straight_until: float = float("-inf")

    def damage(self, now: float, health: float | None, hit: bool) -> bool:
        """Report falling health during a breakout or with a Runner selected."""
        drop = (self.previous_health - health
                if health is not None and self.previous_health is not None else 0.)
        falling = drop > .01 + 1e-9
        # Two smaller hits in a row can arrive before the first legible
        # pack banner. A heal, missing bar or long gap breaks the sequence.
        small_hit = falling and not hit and drop < RAPID_LOSS
        volley = (small_hit and self.last_drop is not None and 0 < now - self.last_drop[0] <= 1.6
                  and drop + self.last_drop[1] >= .05 - 1e-9)
        self.last_drop = (now, drop) if small_hit else None
        self.previous_health = health
        if volley and not self.surrounded(now):
            self.warning(now, "swarm")
        if falling:
            self.straight_until = max(self.straight_until, now + 1.5)
        if health is not None and (hit or health < RETREAT_BELOW):
            duration = 6 if health <= .55 else 4 if hit else 2.5
            self.until = max(self.until, now + duration)
            self.direct_until = max(self.direct_until, now + duration)
            self.straight_until = max(self.straight_until, now + duration)
        if health is not None and (now < self.swarm_until or self.runner_visible) and (hit or falling):
            # A pack remains dangerous after its banner disappears. Keep
            # choosing a breakout path while it is still landing hits.
            self.swarm_until = max(self.swarm_until, now + 5)
            self.direct_until = max(self.direct_until, self.swarm_until)
            return falling
        return False

    def close_enemy(self, now: float) -> None:
        self.until = max(self.until, now + 2.5)
        self.direct_until = max(self.direct_until, now + 1.5)
        self.straight_until = max(self.straight_until, now + 1.5)

    def observe_alerts(self, now: float, lines: tuple[TextLine, ...], *,
                       quick: bool = False) -> str | None:
        """React once per target, even when a banner is also on screen."""
        reason = escape_reason(lines)
        if runner_portrait(lines):
            if not self.runner_visible:
                self.warning(now, "runner")
            elif reason == "runner":
                return None
        elif not quick:
            # Missing one small crop is not evidence that the target changed.
            self.runner_visible = False
        if reason and reason != "runner":
            self.warning(now, reason)
        return reason

    def warning(self, now: float, reason: str | None) -> None:
        # A distant auto-target can remain selected while the player is safe.
        # Repeated close labels and damage keep the escape active independently.
        if reason == "runner":
            if self.runner_visible:
                return
            self.runner_visible = True
        if reason in ("swarm", "reinforcements", "runner"):
            # Start opening a path as the pack approaches, before the next
            # hit. A later reinforcement banner must not shorten a breakout.
            duration = {"swarm": 6, "reinforcements": 4, "runner": 3}[reason]
            self.straight_until = max(self.straight_until, now + 1.5)
            self.swarm_until = max(self.swarm_until, now + duration)
            self.direct_until = max(self.direct_until, self.swarm_until)
        elif reason:
            duration = 6 if reason == "last_stand" else 4
            self.straight_until = max(self.straight_until, now + duration)
            self.until = max(self.until, now + duration)
            self.direct_until = max(self.direct_until, now + (6 if reason == "last_stand" else 1.5))

    def active(self, now: float) -> bool:
        return now < max(self.until, self.swarm_until)

    def surrounded(self, now: float) -> bool:
        return now < self.swarm_until

    def can_skirt_totems(self, now: float, health: float | None) -> bool:
        """A forward curve is safe sooner than turning back after a swarm."""
        return (self.surrounded(now) and now >= self.straight_until
                and health is not None and health >= RESUME_AT)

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
    multiple_enemies: bool = False
    crowded_side: str | None = None

    @property
    def flanked(self) -> bool:
        return self.melee_side in ("both", "surrounded")

    @property
    def group(self) -> bool:
        return self.multiple_enemies or self.flanked

    @property
    def melee_ahead(self) -> bool:
        return self.melee_side in ("centre", "surrounded")

    def safer_turn(self) -> str:
        left_exposure = self.left + self.near_left * 1.5
        right_exposure = self.right + self.near_right * 1.5
        if abs(left_exposure - right_exposure) < .05 and self.melee_side in ("left", "right"):
            return "A" if self.melee_side == "right" else "D"
        return "A" if left_exposure < right_exposure else "D"


def _enemy_labels(red: np.ndarray, green: np.ndarray, blue: np.ndarray) -> tuple[str | None, bool]:
    """React to a pair of approaching enemies before either label is large."""
    # The 864 x 686 view excludes portraits, boss bar, minimap, chat and damage meter.
    ink = ((red > 170) & (green < 49) & (blue < 49)).astype(np.uint8)
    ink[:117] = ink[531:] = 0
    ink[:188, 700:] = 0
    rows = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 14), np.uint8))
    labels = []
    sides = set()
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(rows)[2][1:]:
        if not (8 <= h <= 62 and w >= max(48, 3 * h)):
            continue
        # Reject solid attacks, red beams and broad spell effects.
        letters = ink[y:y+h, x:x+w]
        if not .055 < letters.mean() < .48:
            continue
        glyphs = np.count_nonzero(cv2.connectedComponentsWithStats(letters)[2][1:, 3] >= h * .3)
        if glyphs < (6 if h < 10 or w < 58 else 5 if h < 14 or w < 72 else 3):
            continue
        centre = x + w / 2
        location = "left" if centre < 380 else "right" if centre > 484 else "centre"
        # A name and its centred subtitle (e.g. a faction) belong to
        # one unit. Two vertically adjacent rows must not invent a pack.
        if any(abs(centre-cx) < .15*max(w, width) and abs(y-cy) < 1.8*max(h, height)
               for _, _, width, height, cx, cy in labels):
            continue
        sides.add(location)
        labels.append((w*h, location, w, h, centre, y))
    if not labels:
        return None, False
    _, side, width, height, _, _ = max(labels)
    if len(labels) == 1:
        return (side if height >= 20 and width >= 96 else None), False
    # A large label on one flank should not hide enemies on the other.
    # If the middle is occupied too, don't advertise it as an opening.
    if "left" in sides and "right" in sides:
        return ("surrounded" if "centre" in sides else "both"), True
    if "centre" in sides and len(sides) > 1:
        side = "left" if "left" in sides else "right"
    return side, True


def _crowded_flank(rgb: np.ndarray) -> str | None:
    """Compare visual clutter beside the player when names are obscured.

    Dense silhouettes and combat effects can hide the ground. Scenery can
    look similar, so this is a route preference only during a known breakout.
    """
    def density(x: int) -> float:
        strip = rgb[271:510, x:x+240]
        contrast = cv2.morphologyEx(strip, cv2.MORPH_GRADIENT, np.ones((9, 9), np.uint8))
        return float((contrast.max(axis=2) > 90).mean())

    left, right = density(50), density(574)
    if max(left, right) < .20 or abs(left-right) < .16:
        return None
    return "left" if left > right else "right"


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
    side, multiple = _enemy_labels(red, green, blue)
    return OrangeHazard(risk, left, near_left, underfoot, right, near_right, ring, ahead_red,
                        side, lanes, multiple, _crowded_flank(rgb))
