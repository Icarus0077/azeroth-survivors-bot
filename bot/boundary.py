"""Recognize zone-edge warnings without reacting forever to old chat lines."""

from __future__ import annotations

from dataclasses import dataclass

from bot.vision import TextLine


def boundary_warning_count(lines: tuple[TextLine, ...]) -> int:
    """Count visible edge warnings, including small OCR errors in 'cannot'."""
    return sum("leave" in line.text.casefold() and "battlefield" in line.text.casefold()
               and line.x < .35 and line.y > .7 for line in lines)


@dataclass
class BoundaryTracker:
    max_count: int = 0
    clear_frames: int = 0
    stalled_frames: int = 0

    def update(self, lines: tuple[TextLine, ...], displacement: float | None,
               walked_forward: bool, escaping: bool = False) -> bool:
        """Signal a new warning or an escape step blocked by a corner."""
        count = boundary_warning_count(lines)
        if count:
            self.clear_frames = 0
            fresh = count > self.max_count
            self.max_count = max(self.max_count, count)
        else:
            self.clear_frames += 1
            if self.clear_frames >= 3:
                self.max_count = 0
            fresh = False
        # Chat retains old edge warnings after the player has moved away.
        # Only a fresh warning or a blocked step during the actual edge
        # escape should cause another boundary maneuver. Other collisions
        # belong to the obstacle tracker.
        if escaping and walked_forward and displacement is not None and displacement < .8:
            self.stalled_frames += 1
        else:
            self.stalled_frames = 0
        stuck = self.stalled_frames >= 1
        if stuck:
            self.stalled_frames = 0
        return fresh or stuck
