"""Read ZoneGuide's visible HUD. Never drive from an old position or a partial frame."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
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


@lru_cache(maxsize=4)
def _grids(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    # UIParent is scaled separately from the Brave viewport. In particular
    # the 90% HUD starts at x=324 instead of x=360 in a 1727px screenshot.
    scales = np.arange(500, 1501, dtype=float)[:, None] / 1000
    xs = (scales * (np.arange(64) + 60.5) * width / 288).astype(int)
    ys = (scales * (np.arange(4) + .5) * height / 192).astype(int)
    return xs, ys


def decode(image: Image.Image) -> Reading | None:
    """Find the sync word at the game's UI scale and verify the full packet."""
    w, h = image.size
    top = round(100 * h / 1371)
    if w < 576 or h-top < 384:
        return None
    xs, ys = _grids(w, h-top)
    crop = np.asarray(image.crop((0, top, xs[-1,-1]+1, top+ys[-1,-1]+1)).convert("L"))
    # Only the first 16 bits are needed to narrow the scale candidates.
    header = np.packbits(crop[ys[:, :1], xs[:, :16]] > 127, axis=1)
    matches = np.flatnonzero((header[:, 0] == 165) & (header[:, 1] == 196))
    for i in sorted(matches, key=lambda n: abs(n - matches[len(matches)//2])):
        reading = _packet(crop, xs[i], ys[i])
        if reading is not None:
            return reading
    return None


def _packet(crop: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> Reading | None:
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
    bypass_position: Point | None = None
    bypass_until: float = 0
    orbit: int = 1
    _totem_offset: int = 0
    _kill_offset: int = 0
    _serial_offset: int = 0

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
        # A single bot process covers one run. The game's HUD can restart
        # its local counters and coordinate origin partway through that run.
        if self.last and (sample.kills + self._kill_offset < self.last.kills
                          or sample.serial + self._serial_offset < self.last.serial
                          or (not sample.serial and sample.totems + self._totem_offset < self.last.totems)):
            # On the first packet of a restarted HUD the active group is
            # included again. Use it as the new baseline, not as fresh casts.
            self._totem_offset = self.last.totems - sample.totems
            self._kill_offset = self.last.kills
            self._serial_offset = self.last.serial
            self.terrain.reset()
            self.bypass_position = None
        total = max(self.last.totems if self.last else 0, sample.totems+self._totem_offset)
        sample = replace(sample, totems=total,
                         kills=sample.kills+self._kill_offset, serial=sample.serial+self._serial_offset)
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
        for vec in (sample.cache, sample.alternate):
            if vec is None:
                continue
            # The live game uses IDs larger than the HUD's 16-bit field.
            # The same cache can also change rank from nearest to second.
            position = (sample.position[0] + vec[0], sample.position[1] + vec[1])
            if (self.bypass_position and now < self.bypass_until
                    and math.dist(self.bypass_position, position) < 1.5):
                continue
            if not self.terrain.avoid(unit(vec), now):
                return relative(vec, heading)
        return None

    def blocked_chest(self, sample: Reading, now: float, bearing: CacheBearing | None = None,
                      heading: Point | None = None) -> None:
        vector = sample.cache
        if bearing is not None and heading:
            x, y = heading
            vector = (x*bearing.forward - y*bearing.right, y*bearing.forward + x*bearing.right)
        if vector is not None:
            self.bypass_position = (sample.position[0] + vector[0], sample.position[1] + vector[1])
            self.bypass_until = now + 20

    def guard(self, sample: Reading | None, heading: Point | None,
              navigation: NavigationMemory, now: float) -> Avoidance | None:
        if sample:
            danger = self.terrain.avoid(heading, now)
            if danger:
                return danger
        return navigation.avoid(heading, now, nearby_edges_only=bool(sample))

    @staticmethod
    def roam_turn(sample: Reading, heading: Point) -> str | None:
        # This is a preference while wandering, not a collision. A short
        # walking turn must never start a multi-step boundary recovery.
        x, y = sample.position
        home = relative((-x, -y), heading)
        if home.distance > 36 and home.forward <= 0:
            return "A" if home.right < 0 else "D"
        return None

    def rear_blocked(self, sample: Reading | None, heading: Point | None,
                     navigation: NavigationMemory, now: float) -> bool:
        if heading is None:
            return False
        rear = -heading[0], -heading[1]
        return self.guard(sample, rear, navigation, now) is not None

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
