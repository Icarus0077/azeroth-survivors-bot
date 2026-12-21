"""Detect broad orange ground warnings without chasing every fire spark."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class OrangeHazard:
    risk: bool = False
    left: float = 0.0
    near_left: float = 0.0
    underfoot: float = 0.0
    right: float = 0.0
    near_right: float = 0.0

    def safer_turn(self) -> str:
        left_exposure = self.left + self.near_left * 1.5
        right_exposure = self.right + self.near_right * 1.5
        return "A" if left_exposure < right_exposure else "D"


def detect_orange_hazard(image: Image.Image) -> OrangeHazard:
    """Look for connected orange areas ahead or beside the player's feet."""
    rgb = cv2.resize(np.asarray(image.convert("RGB")), (864, 686), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue, saturation, value = cv2.split(hsv)
    red, green, blue = (rgb[:, :, i].astype(np.int16) for i in range(3))
    orange = ((hue <= 24) & (saturation > 95) & (value > 85)
              & (red > green * 1.1) & (green > blue * 1.28)).astype(np.uint8)
    # Thin totem beams, sparks and damage numbers do not cover the ground.
    broad = cv2.morphologyEx(orange, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    height, width = broad.shape

    def fraction(x1: float, x2: float, y1: float, y2: float) -> float:
        patch = broad[round(height * y1):round(height * y2), round(width * x1):round(width * x2)]
        return float(patch.mean())

    left = fraction(.20, .40, .42, .68)
    near_left = fraction(.25, .43, .65, .82)
    underfoot = fraction(.43, .57, .65, .82)
    right = fraction(.60, .80, .42, .68)
    near_right = fraction(.57, .75, .65, .82)
    risk = (underfoot >= .27 or near_left >= .55 or near_right >= .55
            or (underfoot >= .12 and max(near_left, near_right) >= .26)
            or (left >= .25 and near_left >= .08)
            or (right >= .25 and near_right >= .08))
    return OrangeHazard(risk, left, near_left, underfoot, right, near_right)
