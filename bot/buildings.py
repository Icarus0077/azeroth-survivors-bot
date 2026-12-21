"""Screen cues for avoiding entrances and finding a way back outside."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class BuildingEstimate:
    inside: bool = False
    exit_x: float | None = None
    turn_away: str | None = None


# Use the same HUD proportions as the minimap reader, at half resolution.
_X, _Y = np.meshgrid(np.arange(-40, 41), np.arange(-40, 41))
_R2 = _X**2 + _Y**2
_MAP_RING = (13**2 < _R2) & (_R2 < 39**2)
_ARROW = _R2 < 12**2


def _indoors(frame: np.ndarray) -> bool:
    # The Blacksmith hides terrain but keeps the bright player arrow.
    # A darkened menu or a black frame alone is not evidence of being inside.
    minimap = frame[78:159, 759:840]
    return (np.mean(minimap[_MAP_RING].max(axis=1) < 4) > .88
            and np.count_nonzero(minimap[_ARROW].min(axis=1) > 115) >= 8)


def _exit_x(frame: np.ndarray) -> float | None:
    """Look for a continuous patch of outdoor grass through a doorway."""
    view = frame[177:451, 10:854].copy()
    view[:61, :162] = 0  # damage meter
    view[:14, 713:] = 0  # minimap
    grass = cv2.inRange(cv2.cvtColor(view, cv2.COLOR_RGB2HSV), (25, 60, 21), (43, 220, 128))
    dense = cv2.boxFilter(grass, cv2.CV_32F, (17, 17)) > 109
    count, _, stats, centers = cv2.connectedComponentsWithStats(dense.astype(np.uint8))
    if count <= 1:
        return None
    best = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
    if stats[best, cv2.CC_STAT_AREA] < 1300 or stats[best, cv2.CC_STAT_HEIGHT] < 36:
        return None
    return float((centers[best, 0] + 10) / frame.shape[1])


def detect_building(image: Image.Image, *, in_river: bool = False) -> BuildingEstimate:
    frame = cv2.resize(np.asarray(image), (864, 686), interpolation=cv2.INTER_AREA)
    if _indoors(frame):
        return BuildingEstimate(inside=True, exit_x=_exit_x(frame))

    # Exclude HUD edges. A broad muted facade plus long upright posts and
    # beams distinguishes the doorway from a gray path, water or small props.
    view = frame[126:442, 186:678]
    hsv = cv2.cvtColor(view, cv2.COLOR_RGB2HSV)
    wall = cv2.inRange(hsv, (0, 0, 23), (179, 42, 155))
    if np.mean(wall[:230, 110:382]) < .4 * 255:
        return BuildingEstimate()
    lines = cv2.createLineSegmentDetector().detect(cv2.cvtColor(view, cv2.COLOR_RGB2GRAY))[0]
    if lines is None:
        return BuildingEstimate()
    x1, y1, x2, y2 = lines.reshape(-1, 4).T
    dx, dy = np.abs(x2 - x1), np.abs(y2 - y1)
    posts = (dy >= 47) & (dx < .31 * dy)
    beams = (dx >= 60) & (dy < .55 * dx)
    if not np.any(posts) or (np.count_nonzero(beams) < 2 and np.count_nonzero(posts) < 3):
        return BuildingEstimate()
    # Rock faces beside the river form vertical edges too. During a river
    # escape require a post and two fairly level beams before turning away.
    if in_river and (not np.any(posts & (dx < .15 * dy))
                     or np.count_nonzero(beams & (dy < .23 * dx)) < 2):
        return BuildingEstimate()
    # Turn toward the side with less wall. Recheck before walking forward.
    direction = "A" if wall[:230, :200].mean() < wall[:230, -200:].mean() else "D"
    return BuildingEstimate(turn_away=direction)
