"""Locate the guardian flag and river banks on the fixed north-up minimap."""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class CacheBearing:
    distance: float
    forward: float
    right: float


@dataclass
class CacheBudget:
    """Keep the last readable HUD values across brief OCR gaps."""

    gold: int | None = None
    cost: int | None = None
    seen_at: float = float("-inf")

    def observe(self, gold: int | None, cost: int | None, now: float) -> None:
        if gold is not None and cost is not None and gold >= 0 and cost > 0:
            self.gold, self.cost, self.seen_at = gold, cost, now

    def affordable(self, now: float) -> bool:
        return (self.gold is not None and self.cost is not None
                and 0 <= now - self.seen_at <= 15
                and self.gold >= self.cost)

    def invalidate(self) -> None:
        self.seen_at = float("-inf")


def find_lair(image: Image.Image) -> CacheBearing | None:
    """The red flag marks a guardian. It is not evidence of a cache."""
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    sx, sy = width / 1727, height / 1371
    player_x, player_y = 1599 * sx, 233 * sy
    x0, x1 = round(1480 * sx), round(1700 * sx)
    y0, y1 = round(125 * sy), round(345 * sy)
    crop = rgb[y0:y1, x0:x1]
    red, green, blue = (crop[:, :, i].astype(np.int16) for i in range(3))
    mask = ((red > 100) & (red > green * 1.5) & (red > blue * 1.5) & (green < 120)).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    count, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    flags: list[tuple[float, float, float]] = []
    for i in range(1, count):
        _, _, box_w, box_h, area = stats[i]
        cx, cy = centers[i] + (x0, y0)
        dx, dy = cx - player_x, cy - player_y
        distance = math.hypot(dx / sx, dy / sy)
        if (8 < area / (sx * sy) < 500 and 14 < box_w / sx < 24 and 14 < box_h / sy < 24
                and 8 < distance < 105):
            flags.append((distance, dx / sx, dy / sy))
    if not flags:
        return None
    distance, dx, dy = min(flags)
    heading = _heading(rgb, sx, sy)
    if heading is None:
        return None
    heading_x, heading_y = heading
    forward = dx * heading_x + dy * heading_y
    right = -dx * heading_y + dy * heading_x
    return CacheBearing(distance, float(forward), float(right))


def _heading(rgb: np.ndarray, sx: float, sy: float) -> tuple[float, float] | None:
    ax0, ax1 = round(1574 * sx), round(1626 * sx)
    ay0, ay1 = round(210 * sy), round(262 * sy)
    arrow = rgb[ay0:ay1, ax0:ax1].astype(np.int16)
    hi = np.max(arrow, axis=2)
    lo = np.min(arrow, axis=2)
    white = ((arrow[:, :, 0] > 130) & (arrow[:, :, 1] > 130) & (arrow[:, :, 2] > 130)
             & (hi - lo < 65)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white)
    candidates = [i for i in range(1, count) if 35 < stats[i, cv2.CC_STAT_AREA] / (sx * sy) < 130]
    if not candidates:
        return None
    component = max(candidates, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    ys, xs = np.where(labels == component)
    # The dark blue hub rotates with the arrow. A fixed pivot can turn
    # a slightly north-east bearing into north-west on the 90% HUD.
    r, g, b = arrow[:, :, :3].transpose(2, 0, 1)
    dark = ((r < 75) & (g < 75) & (b > r + 12) & (b > g + 8)).astype(np.uint8)
    _, _, blobs, centers = cv2.connectedComponentsWithStats(dark)
    hubs = [(x/sx, y/sy) for (_, _, w, h, area), (x, y) in zip(blobs[1:], centers[1:])
            if 18 <= area/(sx*sy) <= 68 and 4 <= w/sx <= 11 and 4 <= h/sy <= 11
            and math.hypot(x/sx-24, y/sy-25) < 10
            and 4 <= math.hypot((xs.mean()-x)/sx, (ys.mean()-y)/sy) <= 12]
    if len(hubs) == 1:
        px, py = xs/sx - hubs[0][0], ys/sy - hubs[0][1]
    else:
        px = (xs + ax0) / sx - 1599
        py = (ys + ay0) / sy - 232
    furthest = np.argsort(px * px + py * py)[-5:]
    heading_x, heading_y = float(np.mean(px[furthest])), float(np.mean(py[furthest]))
    heading_length = math.hypot(heading_x, heading_y)
    if heading_length < 5:
        return None
    return heading_x / heading_length, heading_y / heading_length


_Y, _X = np.mgrid[-31:32, -31:32]
_NEAR = (15**2 < _X**2 + _Y**2) & (_X**2 + _Y**2 < 31**2)


def bank_turn(image: Image.Image) -> float | None:
    """Signed degrees to turn inland when Arathi's river is beside the player."""
    rgb = np.asarray(image)
    sx, sy = image.width / 1727, image.height / 1371
    region = rgb[round(205 * sy):round(268 * sy), round(1568 * sx):round(1631 * sx)]
    if not region.size:
        return None
    patch = cv2.resize(region, (63, 63), interpolation=cv2.INTER_NEAREST)
    r, g, b = patch[:, :, :3].astype(np.int16).transpose(2, 0, 1)
    # Arathi's river is a dark green strip. Ignore the arrow at the centre,
    # small specks, and cases where the strip has no clear direction.
    river = (_NEAR & (r >= 44) & (r <= 54) & (g >= 54) & (g <= 62)
             & (b >= 17) & (b <= 32) & (g - r >= 5))
    if np.count_nonzero(river) < 160:
        return None
    dx, dy = -float(_X[river].mean()), -float(_Y[river].mean())
    if math.hypot(dx, dy) < 10:
        return None
    heading = _heading(rgb, sx, sy)
    if heading is None:
        return None
    hx, hy = heading
    return math.degrees(math.atan2(hx * dy - hy * dx, hx * dx + hy * dy))


_MY, _MX = np.mgrid[-70:71, -70:71]
_TERRAIN = (24**2 < _MX**2 + _MY**2) & (_MX**2 + _MY**2 < 70**2)


def map_texture(image: Image.Image) -> np.ndarray | None:
    """Keep the north-up terrain in a small image for comparing consecutive steps."""
    sx, sy = image.width / 1727, image.height / 1371
    bounds = (round(1519 * sx), round(156 * sy), round(1680 * sx), round(317 * sy))
    # The blue channel separates grass, rock and river on this minimap.
    blue = np.asarray(image.crop(bounds).resize((161, 161)).getchannel("B"))
    if np.count_nonzero(blue > 3) < 4000:
        return None
    return np.clip(blue, 2, 60)


def map_translation(before: np.ndarray | None,
                    after: np.ndarray | None) -> tuple[float, float] | None:
    """Return terrain shift in north-up minimap pixels between two frames."""
    if before is None or after is None:
        return None
    core = before[10:-10, 10:-10]
    mask = (_TERRAIN & (core > 3) & (core < 59)).astype(np.uint8)
    count = int(mask.sum())
    if count < 4000 or np.std(core[mask != 0]) < 3:
        return None
    scores = cv2.matchTemplate(after, core, cv2.TM_SQDIFF, mask=mask)
    error, _, (x, y), _ = cv2.minMaxLoc(scores)
    # A menu or new icon can obscure the texture. Do not treat a poor match
    # as evidence of movement or of standing still.
    if not math.isfinite(error) or error / count > 8**2:
        return None
    return float(x - 10), float(y - 10)


def map_displacement(before: np.ndarray | None, after: np.ndarray | None) -> float | None:
    """Return travel in map pixels, ignoring the rotating arrow and the HUD rim."""
    shift = map_translation(before, after)
    return None if shift is None else math.hypot(*shift)


def map_heading(image: Image.Image) -> tuple[float, float] | None:
    """Return the player arrow's north-up forward direction."""
    return _heading(np.asarray(image.convert("RGB")), image.width / 1727, image.height / 1371)
