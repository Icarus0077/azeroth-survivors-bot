"""Read ZoneGuide's visible HUD. Never drive from an old position or a partial frame."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np
from PIL import Image

from bot.minimap import CacheBearing, CacheBudget
from bot.obstacles import Avoidance, NavigationMemory

Point = tuple[float, float]
ZONES = (None, "Elwynn Forest", "Duskwood", "Warsong Gulch", "Un'Goro Crater",
         "Arathi Basin", "Feralas", "Gurubashi Arena", "Scarlet Monastery",
         "Alterac Valley", "Blackrock Mountain", "Scholomance", "Gates of Ahn'Qiraj",
         "Naxxramas")
KINDS = (None, "elite", "guardian", "boss", "finalBoss")


@dataclass(frozen=True)
class Reading:
    zone: str | None
    kind: str | None
    serial: int
    kills: int
    bosses: int
    target: Point | None
    cache: Point | None
    position: Point
    totems: int
    last_gap: float | None
    last_totem: Point | None
    cooldown: float | None
    cache_id: int
    alternate: Point | None
    tick: int


def decode(image: Image.Image) -> Reading | None:
    """Sample cell centres, including the browser chrome added by CdpSession."""
    w, h = image.size
    top = round(100 * h / 1371)
    step_x, step_y = w / 288, (h - top) / 192
    if min(step_x, step_y) < 2:
        return None
    xs = ((np.arange(64) + 60.5) * step_x).astype(int)
    ys = ((np.arange(4) + .5) * step_y).astype(int)
    crop = np.asarray(image.crop((0, top, xs[-1]+1, top+ys[-1]+1)).convert("L"))
    samples = crop[np.ix_(ys, xs)]
    if np.any((samples > 90) & (samples < 165)):
        return None
    b = np.packbits(samples > 127).tobytes()
    if b[:2] != b"\xa5\xc4" or b[2] >= len(ZONES) or b[3] >= len(KINDS):
        return None
    first = second = 0
    for value in b[:30]:
        first = (first + value) % 255
        second = (second + first) % 255
    if (first, second) != (b[30], b[31]):
        return None

    def word(i: int) -> int:
        return b[i]*256 + b[i+1]

    def vector(i: int) -> Point | None:
        x, y = word(i), word(i+2)
        if not x or not y:
            return None
        return (x - 32768)/4, (y - 32768)/4

    pos = vector(15)
    if pos is None:
        return None
    return Reading(ZONES[b[2]], KINDS[b[3]], b[4], b[5], b[6],
                   vector(7), vector(11), pos, word(19),
                   b[21]/4 if b[21] < 255 else None,
                   ((b[22]-128)/4, (b[23]-128)/4) if word(19) else None,
                   b[24]/10 if b[24] < 255 else None, word(25),
                   (b[27]-128, b[28]-128) if b[27] and b[28] else None, b[29])


def relative(direction: Point, heading: Point) -> CacheBearing:
    x, y = direction
    hx, hy = heading
    return CacheBearing(math.hypot(x, y), x*hx + y*hy, -x*hy + y*hx)


def unit(v: Point) -> Point:
    size = math.hypot(*v)
    return (v[0]/size, v[1]/size) if size else (0., 0.)


@dataclass
class Guide:
    goal: int = 100
    spacing: float = 5
    last: Reading | None = None
    changed_at: float = float("-inf")
    # Unlike persistent minimap marks these are in metres from this run's spawn.
    terrain: NavigationMemory = field(default_factory=lambda: NavigationMemory(
        boundary_radius=15, obstacle_radius=6))
    bypass_id: int | None = None
    bypass_until: float = 0
    orbit: int = 1

    @classmethod
    def from_memory(cls, data: dict) -> Guide:
        goals = data.get("user_goals")
        if not isinstance(goals, dict):
            return cls()
        goal = goals.get("totems_per_run")
        spacing = goals.get("totem_spacing_meters")
        return cls(goal if type(goal) is int and 0 < goal <= 65535 else 100,
                   spacing if type(spacing) in (float, int) and 0 < spacing <= 30 else 5)

    def observe(self, sample: Reading | None, now: float) -> Reading | None:
        if sample is None:
            return None
        if self.last is None or sample.tick != self.last.tick:
            self.changed_at = now
        elif now - self.changed_at > 1.5:
            return None
        self.last = sample
        self.terrain.x, self.terrain.y = sample.position
        return sample

    def needs_totems(self, seconds: int, duration: int) -> bool:
        if self.last is None:
            return True
        return (self.last.totems < self.goal and
                (self.last.totems <= self.goal * (seconds + 60) / duration
                 or (self.last.last_gap or 0) > self.spacing * 1.5))

    def chest(self, sample: Reading, heading: Point, now: float,
              budget: CacheBudget, health: float | None) -> CacheBearing | None:
        if sample.kind or not budget.affordable(now) or (health is not None and health < .72):
            return None
        caches = [sample.cache, sample.alternate]
        if sample.cache_id == self.bypass_id and now < self.bypass_until:
            caches = caches[1:]
        for vec in caches:
            if vec is not None and not self.terrain.avoid(unit(vec), now):
                return relative(vec, heading)
        return None

    def blocked_chest(self, sample: Reading, now: float) -> None:
        self.bypass_id, self.bypass_until = sample.cache_id, now + 20

    def guard(self, sample: Reading, heading: Point, now: float, pursuing: bool) -> Avoidance | None:
        danger = self.terrain.avoid(heading, now)
        if danger:
            return danger
        # Keep exploratory loops local. Actual objectives can lie farther
        # away, but never override a known boundary or obstacle.
        x, y = sample.position
        if not pursuing and math.hypot(x, y) > 36 and relative((x, y), heading).forward >= 0:
            return Avoidance(unit((-x, -y)), True, "D")
        return None

    def rear_blocked(self, sample: Reading | None, heading: Point | None,
                     navigation: NavigationMemory, now: float) -> bool:
        if heading is None:
            return False
        rear = -heading[0], -heading[1]
        return bool(navigation.avoid(rear, now) or
                    (sample and self.terrain.avoid(rear, now)))

    def course(self, sample: Reading, heading: Point, now: float,
               retreating: bool = False, escape: bool = False) -> CacheBearing | None:
        """Range control first. Bias the safe arc away from the last cast."""
        target = sample.target
        spread = (sample.last_totem is not None and sample.cooldown is not None
                  and sample.cooldown <= 1.2 and math.hypot(*sample.last_totem) < self.spacing)
        if target is None:
            if (not sample.last_totem or sample.cooldown is None
                    or sample.cooldown > 1.2 or sample.kind or retreating or escape):
                return None
            x, y = sample.last_totem
            distance = math.hypot(x, y)
            if distance < .5:
                return None
            # Move out to the requested gap, then bend the route rather
            # than stopping or turning back into the previous pack.
            if spread:
                path = (-x, -y)
            elif relative((x, y), heading).forward < 0:
                path = (-y, x) if x*heading[1] > y*heading[0] else (y, -x)
            else:
                return None
            return None if self.terrain.avoid(unit(path), now) else relative(path, heading)
        distance = math.hypot(*target)
        x, y = unit(target)
        if not distance:
            return CacheBearing(1, 1, 0)
        if escape or distance < 8 or (retreating and distance < 16):
            danger = self.terrain.avoid((-x, -y), now)
            if not danger:
                return relative((-x, -y), heading)
            # The direct retreat hits an edge. Get off the attack line on
            # the tangent that leads inland, without walking at the enemy.
            for path in ((-y, x), (y, -x)):
                if (relative(path, danger.heading).forward >= 0
                        and not self.terrain.avoid(path, now)):
                    return relative(path, heading)
            return None
        # Move on the tangent at ~12 m, close back into automatic spell
        # range if the target gets away, open up as health drops.
        radius = 18 if retreating else 12
        radial = max(-1, min(1, (distance - radius)/5))
        if retreating:
            radial = min(0, radial)
        side = math.sqrt(1 - radial**2)
        if spread:
            tx, ty = sample.last_totem
            if abs(x*ty - y*tx) > .5:
                self.orbit = -1 if x*ty - y*tx > 0 else 1
        for sign in (self.orbit, -self.orbit):
            direction = (radial*x - sign*side*y, radial*y + sign*side*x)
            if not self.terrain.avoid(direction, now):
                self.orbit = sign
                return relative(direction, heading)
        return None
