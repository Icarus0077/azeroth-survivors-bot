"""Detect forward movement blocked by trees, rocks or other solid scenery."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ObstacleTracker:
    stalled_frames: int = 0
    turn_frames: int = 0

    def update(self, displacement: float | None, walked_forward: bool,
               safe_ground: bool, recovering: bool = False) -> bool:
        """Use fewer retries while already following a collision detour."""
        if not safe_ground or displacement is None or displacement >= .8:
            self.stalled_frames = 0
            self.turn_frames = 0
            return False
        if not walked_forward:
            self.turn_frames += 1
            if self.turn_frames > 3:
                self.stalled_frames = 0
            return False
        self.turn_frames = 0
        self.stalled_frames += 1
        # A failed forward probe during an active detour is already evidence
        # that this flank is blocked. Do not spend another step on the tree or
        # wall before trying a wider route.
        if self.stalled_frames < (1 if recovering else 2):
            return False
        self.stalled_frames = 0
        return True


@dataclass
class WaterStallTracker:
    """Stop an endless bank-side turn that never changes minimap position."""

    stalled_frames: int = 0

    def update(self, displacement: float | None, last_action: str | None,
               near_water: bool) -> bool:
        if (not near_water or last_action not in {"bank_turn", "water_avoidance", "shore_scan"}
                or displacement is None or displacement >= .8):
            self.stalled_frames = 0
            return False
        self.stalled_frames += 1
        if self.stalled_frames < 3:
            return False
        self.stalled_frames = 0
        return True
