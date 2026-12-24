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

    def update(self, lines: tuple[TextLine, ...], displacement: float | None,
               walked_forward: bool, escaping: bool = False) -> bool:
        """Signal a new edge warning, leaving other collisions to obstacle recovery."""
        count = boundary_warning_count(lines)
        if count:
            self.clear_frames = 0
            fresh = count > self.max_count
            self.max_count = max(self.max_count, count)
        else:
            self.clear_frames += 1
            if self.clear_frames >= 12:
                self.max_count = 0
            fresh = False
        # A forward escape can hit a tree or a ruin beside the edge. Repeating
        # the edge maneuver there causes the same wall loop; the movement
        # tracker handles stalls separately.
        return fresh
