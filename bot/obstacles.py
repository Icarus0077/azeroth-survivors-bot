"""Detect forward movement blocked by trees, rocks or other solid scenery."""

from __future__ import annotations

from dataclasses import dataclass, field
import math


@dataclass
class BlockedApproach:
    x: float
    y: float
    forward: tuple[float, float]
    turn: str
    radius: float
    expires: float
    armed: bool = False
    boundary: bool = False


@dataclass(frozen=True)
class Avoidance:
    heading: tuple[float, float]
    boundary: bool
    turn: str


@dataclass
class NavigationMemory:
    """Avoid revisiting a recently observed collision on the local minimap."""

    x: float = 0.0
    y: float = 0.0
    missed_translations: int = 0
    blocked: list[BlockedApproach] = field(default_factory=list)
    boundary_radius: float = 36.0
    obstacle_radius: float = 20.0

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
                 now: float, *, boundary: bool = False) -> bool:
        # A single failed map match can happen on the very frame that shows
        # the collision. Its position is slightly stale but still useful with
        # the buffer around each blocked patch.
        if heading is None or self.missed_translations > 1:
            return False
        radius = self.boundary_radius if boundary else self.obstacle_radius
        lifetime = 2700.0 if boundary else 600.0
        approach = BlockedApproach(self.x, self.y, heading, turn, radius,
                                   now + lifetime, boundary=boundary)
        self.blocked = [item for item in self.blocked
                        if item.expires > now and not (
                            item.boundary == boundary
                            and (item.x - self.x)**2 + (item.y - self.y)**2 < 16
                            and item.forward[0] * heading[0] + item.forward[1] * heading[1] > .75)]
        self.blocked.append(approach)
        self.blocked = self.blocked[-64:]
        return True

    def avoid(self, heading: tuple[float, float] | None, now: float, *,
              nearby_edges_only: bool = False, short_step: bool = False) -> Avoidance | None:
        """Turn away before walking into a recently found edge or solid hill."""
        if heading is None or self.missed_translations:
            return None
        self.blocked = [item for item in self.blocked if item.expires > now]
        threats: list[tuple[float, tuple[float, float], BlockedApproach]] = []
        for item in reversed(self.blocked):
            dx, dy = self.x - item.x, self.y - item.y
            distance = math.hypot(dx, dy)
            # With live world coordinates, use old minimap hits only as a
            # local warning near an actual edge. A long projected line or a
            # cluster of old stalls can otherwise wall off the spawn itself.
            if nearby_edges_only and (not item.boundary or distance > 20):
                continue
            if item.boundary:
                # The game edge continues sideways beyond the exact point of
                # contact. Treat a confirmed hit as a local border segment.
                inland = -(dx * item.forward[0] + dy * item.forward[1])
                lateral = abs(dx * item.forward[1] - dy * item.forward[0])
                margin = min(12, item.radius) if nearby_edges_only else item.radius
                if (not -5 <= inland < margin or lateral > 80
                        or heading[0] * item.forward[0]
                        + heading[1] * item.forward[1] < .25):
                    continue
                away = -item.forward[0], -item.forward[1]
                weight_distance = max(0.0, inland) + lateral * .12
            else:
                if distance >= item.radius or (short_step and distance > 7):
                    continue
                if distance > 4:
                    away = dx / distance, dy / distance
                    # Tangential routes can pass beside a solid object.
                    if heading[0] * away[0] + heading[1] * away[1] > -.35:
                        continue
                else:
                    if heading[0] * item.forward[0] + heading[1] * item.forward[1] < .35:
                        continue
                    away = -item.forward[0], -item.forward[1]
                weight_distance = distance
            threats.append((weight_distance, away, item))
        if not threats:
            return None
        # A hill can sit beside a zone edge. Steer between their safe sides
        # instead of allowing the latest collision to point into the other.
        dx = dy = 0.0
        for distance, away, item in threats:
            weight = max(.1, 1 - distance / item.radius)
            dx += weight * away[0]
            dy += weight * away[1]
        length = math.hypot(dx, dy)
        nearest = min(threats, key=lambda threat: threat[0])
        target = ((dx / length, dy / length) if length > .1 else nearest[1])
        return Avoidance(target, any(item.boundary for _, _, item in threats), nearest[2].turn)

    def turn_away(self, heading: tuple[float, float] | None, now: float) -> str | None:
        if heading is None or self.missed_translations:
            return None
        self.blocked = [item for item in self.blocked if item.expires > now]
        for item in reversed(self.blocked):
            if (not item.boundary and item.armed
                    and (item.x - self.x)**2 + (item.y - self.y)**2 < item.radius**2
                    and item.forward[0] * heading[0] + item.forward[1] * heading[1] > .75):
                return item.turn
        return None


@dataclass
class ForwardProgress:
    """Track actual progress including the fast frames between OCR passes."""
    last: tuple[float, float] | None = None
    tick: int | None = None
    recent: list[tuple[float, float]] = field(default_factory=list)
    turns: int = 0
    previews: list[bool] = field(default_factory=list)

    def reset(self) -> None:
        self.last = None
        self.tick = None
        self.turns = 0
        self.recent.clear()
        self.previews.clear()

    def update(self, position: tuple[float, float] | None, tick: int | None,
               forward: bool, *, preview: bool = False, breakout: bool = False) -> float | None:
        """Return the size of a blocked step or confined back-and-forth."""
        if position is None or tick is None:
            self.reset()
            return None
        previous, stamp = self.last, self.tick
        self.last, self.tick = position, tick
        if previous is None or stamp is None:
            self.recent.clear()
            return None
        # A duplicate frame cannot establish a collision. Large time gaps
        # may span menus or a restart of the HUD's coordinate origin.
        elapsed = (tick - stamp) % 256
        if elapsed < 3:
            return None
        if elapsed > 24:
            self.recent.clear()
            self.previews.clear()
            return None
        step = math.dist(position, previous)
        if forward or step >= .8:
            self.previews.clear()
        if not forward:
            # A brief turn between two dodge attempts is normal. Repeated
            # obstacle turns on the spot, even with one intervening pivot,
            # can pin the player without ever pressing the forward key.
            self.turns += 1
            if self.turns > 2 or step >= 3:
                self.recent.clear()
            if step < .8:
                self.previews.append(preview)
                self.previews = self.previews[-4:]
                # In a pack even an intervening escape pivot can cost the
                # last few seconds. Still require an actual obstacle cue.
                pinned = breakout and len(self.previews) >= 2 and any(self.previews[-2:])
                if pinned or (preview and sum(self.previews) >= 3):
                    self.previews.clear()
                    return step
            return None
        self.turns = 0
        if step >= 3:
            self.recent.clear()
            return None
        self.recent.append(previous)
        self.recent = self.recent[-3:]
        if step == 0 or (len(self.recent) == 3 and
                         all(math.dist(position, p) < 2.5 for p in self.recent)):
            self.recent.clear()
            return step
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
