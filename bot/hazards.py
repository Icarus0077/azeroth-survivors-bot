"""Detect red and orange ground warnings without chasing every fire spark."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import re

import cv2
import numpy as np
from PIL import Image

from bot.vision import TextLine


RETREAT_BELOW = .80
RESUME_AT = .92
RAPID_LOSS = .12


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


def escape_warning(lines: tuple[TextLine, ...]) -> bool:
    """Only react to an active centre banner. Chat retains old instructions."""
    text = " ".join(line.text.casefold() for line in lines if .23 < line.x < .77 and .24 < line.y < .50)
    text = re.sub(r"[^a-z]+", " ", text)
    return any(phrase in text for phrase in (
        "tether drains", "break the tether", "get away", "move away", "run away", "move out of",
        "pack hunts you", "swarm surrounds you", "wall of foes closes in", "stampede charges through",
    ))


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

    def safer_turn(self) -> str:
        left_exposure = self.left + self.near_left * 1.5
        right_exposure = self.right + self.near_right * 1.5
        return "A" if left_exposure < right_exposure else "D"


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
    return OrangeHazard(risk, left, near_left, underfoot, right, near_right, ring, ahead_red)
