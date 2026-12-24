"""Detect forward movement blocked by trees, rocks or other solid scenery."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BlockedApproach:
    x: float
    y: float
    forward: tuple[float, float]
    turn: str
    radius: float
    expires: float
    armed: bool = False


@dataclass
class NavigationMemory:
    """Avoid revisiting a recently observed collision from the same heading."""

    x: float = 0.0
    y: float = 0.0
    missed_translations: int = 0
    blocked: list[BlockedApproach] = field(default_factory=list)

    def reset(self) -> None:
        self.x = self.y = 0.0
        self.missed_translations = 0
        self.blocked.clear()

    def observe(self, terrain_shift: tuple[float, float] | None) -> None:
        if terrain_shift is None:
            self.missed_translations += 1
            if self.missed_translations >= 2:
                # Without position tracking, old collision coordinates are
                # unsafe to use for steering.
                self.blocked.clear()
            return
        self.missed_translations = 0
        # The map slides opposite to the player's movement.
        self.x -= terrain_shift[0]
        self.y -= terrain_shift[1]
        for item in self.blocked:
            if (item.x - self.x)**2 + (item.y - self.y)**2 >= (item.radius + 5)**2:
                item.armed = True

    def remember(self, heading: tuple[float, float] | None, turn: str,
                 now: float, *, boundary: bool = False) -> None:
        if heading is None or self.missed_translations:
            return
        radius = 18.0 if boundary else 11.0
        lifetime = 90.0 if boundary else 45.0
        approach = BlockedApproach(self.x, self.y, heading, turn, radius, now + lifetime)
        self.blocked = [item for item in self.blocked
                        if item.expires > now and not (
                            (item.x - self.x)**2 + (item.y - self.y)**2 < 16
                            and item.forward[0] * heading[0] + item.forward[1] * heading[1] > .75)]
        self.blocked.append(approach)
        self.blocked = self.blocked[-16:]

    def turn_away(self, heading: tuple[float, float] | None, now: float) -> str | None:
        if heading is None or self.missed_translations:
            return None
        self.blocked = [item for item in self.blocked if item.expires > now]
        for item in reversed(self.blocked):
            if (item.armed and (item.x - self.x)**2 + (item.y - self.y)**2 < item.radius**2
                    and item.forward[0] * heading[0] + item.forward[1] * heading[1] > .75):
                return item.turn
        return None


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
        # Matching a textured minimap at the exact same position after a
        # forward pulse is strong collision evidence. Turn away immediately;
        # only a small nonzero displacement needs a second check.
        if self.stalled_frames < (1 if recovering or displacement == 0 else 2):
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
