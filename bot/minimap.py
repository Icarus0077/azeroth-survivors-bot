"""Locate the nearest cache and the player heading on the fixed north-up minimap."""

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


def find_cache(image: Image.Image) -> CacheBearing | None:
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
    caches: list[tuple[float, float, float]] = []
    for i in range(1, count):
        _, _, box_w, box_h, area = stats[i]
        cx, cy = centers[i] + (x0, y0)
        dx, dy = cx - player_x, cy - player_y
        distance = math.hypot(dx / sx, dy / sy)
        if (8 < area / (sx * sy) < 500 and 14 < box_w / sx < 24 and 14 < box_h / sy < 24
                and 8 < distance < 105):
            caches.append((distance, dx / sx, dy / sy))
    if not caches:
        return None
    distance, dx, dy = min(caches)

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
    px = (xs + ax0) / sx - 1599
    py = (ys + ay0) / sy - 232
    furthest = np.argsort(px * px + py * py)[-5:]
    heading_x, heading_y = float(np.mean(px[furthest])), float(np.mean(py[furthest]))
    heading_length = math.hypot(heading_x, heading_y)
    if heading_length < 5:
        return None
    heading_x, heading_y = heading_x / heading_length, heading_y / heading_length
    forward = dx * heading_x + dy * heading_y
    right = -dx * heading_y + dy * heading_x
    return CacheBearing(distance, float(forward), float(right))
