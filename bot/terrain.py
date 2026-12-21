"""Conservative screen-space water warning for the Arathi terrain."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class WaterEstimate:
    risk: bool
    left: float
    ahead: float
    right: float
    underfoot: float


def _gray_water_fraction(rgb: np.ndarray, x1: float, x2: float, y1: float, y2: float) -> float:
    height, width = rgb.shape[:2]
    patch = rgb[int(height * y1):int(height * y2), int(width * x1):int(width * x2)]
    saturation = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)[:, :, 1]
    return float(np.mean(saturation < 35))


def _river_tint_fraction(rgb: np.ndarray, x1: float, x2: float, y1: float, y2: float) -> float:
    """Distinguish the green-gray river from neutral stone and building walls."""
    height, width = rgb.shape[:2]
    patch = rgb[int(height * y1):int(height * y2), int(width * x1):int(width * x2)]
    hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
    gray = hsv[:, :, 1] < 35
    return float(np.mean(hsv[:, :, 0][gray] > 35)) if np.any(gray) else 0.0


def detect_water(image: Image.Image) -> WaterEstimate:
    """Use low-saturation river texture ahead and below the player.

    The two-depth check avoids mistaking a single gray rock or spell effect for
    a river. The side readings tell movement which bank is more likely nearby.
    """
    rgb = np.asarray(image.convert("RGB"))
    left = _gray_water_fraction(rgb, .20, .38, .29, .43)
    ahead = _gray_water_fraction(rgb, .40, .60, .29, .43)
    right = _gray_water_fraction(rgb, .62, .80, .29, .43)
    underfoot = _gray_water_fraction(rgb, .44, .56, .40, .55)
    # Warn while there is still dry ground under the character. Enemies and
    # effects can hide the centre of the river, so also inspect both sides.
    gray_risk = ((ahead > .65 and underfoot > .20)
                 or (max(left, ahead, right) > .85 and underfoot > .15))
    # Arathi's river is green-gray; stone paths and the Blacksmith walls have
    # the same low saturation but a more neutral hue.
    risk = gray_risk and _river_tint_fraction(rgb, .40, .60, .29, .43) > .55
    return WaterEstimate(risk, left, ahead, right, underfoot)
