"""Use the minimap to walk out of a river and try another path around rocks."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bot.minimap import map_displacement
from bot.terrain import WaterEstimate


class RiverAction(NamedTuple):
    key: str
    seconds: float
    name: str


class RiverEscape:
    # All detours still point partly inland. After two failed steps, try
    # crossing diagonally and then almost parallel to the bank.
    ANGLES = (0, 50, -50, 78, -78)

    def __init__(self) -> None:
        self.active = False
        self.before_walk: np.ndarray | None = None
        self.distance: float | None = None
        self.blocked_steps = 0
        self.detour = 0
        self.detour_steps = 0
        self.dry_frames = 0
        self.scans = 0
        self.made_progress = False
        self.after_retrace: str | None = None
        self.checked_step = False
        self.untracked_steps = 0
        self.align_turns = 0

    def _measure_walk(self, terrain: np.ndarray | None) -> None:
        self.distance = map_displacement(self.before_walk, terrain)
        self.before_walk = None
        if not self.checked_step:
            return
        self.checked_step = False
        if self.distance is None:
            self.untracked_steps += 1
            return
        self.untracked_steps = 0
        if self.distance < 1:
            self.blocked_steps += 1
            if self.blocked_steps >= 2:
                self.detour = (self.detour + 1) % len(self.ANGLES)
                self.detour_steps = 0
                self.blocked_steps = 0
            return
        self.made_progress = True
        self.blocked_steps = 0
        if self.detour:
            self.detour_steps += 1
            if self.detour_steps >= 3:
                self.detour = self.detour_steps = 0

    def plan(self, water: WaterEstimate, inland: float | None, terrain: np.ndarray | None,
             turn_away: str | None, walked_forward: bool) -> RiverAction | None:
        if not self.active:
            self.active = True
            if walked_forward:
                # The last step entered the water. Go straight back first.
                self.before_walk = terrain
                self.checked_step = True
                self.after_retrace = "A" if water.left <= water.right else "D"
                return RiverAction("S", .9, "water_retrace")

        previous_detour = self.detour
        self._measure_walk(terrain)
        retrace_turn = self.after_retrace
        self.after_retrace = None
        # A nearby river can remain on the minimap after reaching land, and
        # rocks/spells can look gray in the camera. Trust repeated dry-foot
        # observations plus actual travel over the stale bank bearing.
        if water.risk or water.surrounded:
            self.dry_frames = 0
        else:
            self.dry_frames += 1
        if self.dry_frames >= 3 and (self.made_progress or self.untracked_steps >= 3):
            self.active = False
            return None

        if turn_away:
            self.detour = 1 if turn_away == "D" else 2
            self.detour_steps = 0
            self.align_turns = 0
            return RiverAction(turn_away, .4, "building_avoidance")

        if inland is not None:
            angle = (inland + self.ANGLES[self.detour] + 180) % 360 - 180
            if abs(angle) > (12 if abs(self.ANGLES[self.detour]) > 65 else 25):
                self.align_turns += 1
                if self.align_turns >= 3:
                    # Near a rock the heading can jump between two values.
                    # Probe the direction with an inland component instead of
                    # rotating forever. Re-measure after this short move.
                    self.align_turns = 0
                    self.before_walk = terrain
                    self.checked_step = True
                    safe_forward = not water.risk and water.underfoot <= .5 and abs(angle) <= 90
                    key = "W" if safe_forward else "S"
                    return RiverAction(key, .35, "shore_probe" if key == "W" else "shore_retrace")
                return RiverAction("D" if angle > 0 else "A", min(.4, max(.1, abs(angle) / 300)),
                                   "river_detour" if self.detour else "river_align")
        elif retrace_turn:
            self.align_turns = 0
            return RiverAction(retrace_turn, .45, "water_avoidance")
        elif previous_detour != self.detour:
            self.align_turns = 0
            angle = self.ANGLES[self.detour] - self.ANGLES[previous_detour]
            return RiverAction("D" if angle > 0 else "A",
                               min(.4, max(.1, abs(angle) / 300)), "river_detour")
        elif water.risk and (water.ahead > .32 or water.underfoot > .3) and self.scans < 3:
            # The arrow can be obscured. Search briefly for a clearer bank,
            # then take a short step instead of turning indefinitely.
            self.align_turns = 0
            self.scans += 1
            return RiverAction("A" if water.left <= water.right else "D", .34, "shore_scan")

        self.scans = 0
        self.align_turns = 0
        self.before_walk = terrain
        self.checked_step = True
        return RiverAction("W", .65 if inland is not None else .4,
                           "shore_climb" if water.risk else "shore_escape")
