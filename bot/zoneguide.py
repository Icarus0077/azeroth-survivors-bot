"""Read ZoneGuide's visible HUD. Never drive from an old position or a partial frame."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from functools import lru_cache
import math

import numpy as np
from PIL import Image

from bot.hazards import OrangeHazard, RETREAT_BELOW, rapid_loss
from bot.minimap import CacheBearing, CacheBudget
from bot.obstacles import Avoidance, NavigationMemory

Point = tuple[float, float]
ZONES = (None, "Elwynn Forest", "Duskwood", "Warsong Gulch", "Un'Goro Crater",
         "Arathi Basin", "Feralas", "Gurubashi Arena", "Scarlet Monastery",
         "Alterac Valley", "Blackrock Mountain", "Scholomance", "Gates of Ahn'Qiraj",
         "Naxxramas")
KINDS = (None, "elite", "guardian", "boss", "finalBoss")
# Distance in metres covered by a moving turn and the next screen read.
STEP_REACH = 9.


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


def dot(a: Point, b: Point) -> float:
    return a[0]*b[0] + a[1]*b[1]


# Include exact tangents so an escape along an edge never has to approach
# the locked enemy. Order breaks ties in favour of the current route.
ARCS = tuple((round(math.cos(math.radians(a)), 10), round(math.sin(math.radians(a)), 10))
             for a in (0, 30, -30, 60, -60, 90, -90, 120, -120, 150, -150, 180))


def melee_zones(reports: object) -> frozenset[str]:
    """Only widen the orbit after repeated confirmed melee deaths in that zone."""
    recent: dict[str, list[bool]] = {}
    if isinstance(reports, list):
        for report in reversed(reports):
            if not isinstance(report, dict) or report.get("outcome") not in ("victory", "defeat"):
                continue
            zone = report.get("zone")
            if not zone or zone not in ZONES:
                continue
            outcomes = recent.setdefault(zone, [])
            if len(outcomes) >= 3:
                continue
            cause = report.get("defeat_cause")
            outcomes.append(report["outcome"] == "defeat" and isinstance(cause, dict)
                            and cause.get("attack") == "Melee")
    return frozenset(zone for zone, deaths in recent.items() if sum(deaths) >= 2)


@dataclass
class Guide:
    goal: int = 100
    spacing: float = 5
    last: Reading | None = None
    changed_at: float = float("-inf")
    # Unlike persistent minimap marks these are in metres from this run's spawn.
    terrain: NavigationMemory = field(default_factory=lambda: NavigationMemory(
        boundary_radius=19, obstacle_radius=11))
    bypass_position: Point | None = None
    bypass_until: float = 0
    pursued_cache: Point | None = None
    pursuit_until: float = 0
    orbit: int = 1
    gaps: deque[float] = field(default_factory=lambda: deque(maxlen=6))
    # ZoneGuide publishes the latest cast, not an exact list of live radii.
    # Keep a few recent measured spots in the current coordinate system.
    casts: deque[tuple[float, Point]] = field(default_factory=lambda: deque(maxlen=4))
    _totem_offset: int = 0
    _kill_offset: int = 0
    _serial_offset: int = 0
    _stall_origin: Point | None = None
    _stall_at: float = float("-inf")
    _stall_tick: int | None = None
    _pivot_origin: Point | None = None
    _pivot_at: float = float("-inf")
    _pivot_count: int = 0
    cautious_zones: frozenset[str] = frozenset()
    closing_m: float = 0.
    boss_rush: bool = False
    _continuous: bool = False
    _exit_direction: Point | None = None
    _exit_until: float = 0.
    _stride: Point | None = None

    @classmethod
    def from_memory(cls, data: dict) -> Guide:
        goals = data.get("user_goals")
        if not isinstance(goals, dict):
            goals = {}
        goal = goals.get("totems_per_run")
        spacing = goals.get("totem_spacing_meters")
        return cls(goal if type(goal) is int and 0 < goal <= 65535 else 100,
                   spacing if type(spacing) in (float, int) and 0 < spacing <= 30 else 5,
                   cautious_zones=melee_zones(data.get("runs")))

    def combat_range(self, sample: Reading) -> float:
        return 14. if sample.zone in self.cautious_zones else 12.

    def _closing_distance(self, sample: Reading) -> tuple[float, bool]:
        """Extrapolate the shrinking gap for at most one screen read."""
        old = self.last
        if (not old or not sample.kind or not sample.target or not old.target
                or (sample.zone, sample.kind, sample.serial) != (old.zone, old.kind, old.serial)):
            return 0., False
        # The HUD counts tenths of a game second and wraps every 25.6 s.
        ticks = (sample.tick - old.tick) % 256
        if not 2 <= ticks <= 18:
            return 0., False
        distance = math.hypot(*sample.target)
        gain = math.hypot(*old.target) - distance
        speed = gain * 10 / ticks
        # A boss dash can exceed ordinary walking speed. Treat it as a
        # warning only, without extrapolating the entire jump into the route.
        if (sample.kind in ("boss", "finalBoss") and distance <= 24
                and ticks <= 12 and gain >= 6 and 10 <= speed <= 65):
            return min(5., distance), True
        if gain < .75 or not 1.5 <= speed <= 18:
            return 0., False
        return min(5., .8 * speed), False

    def incoming(self, sample: Reading | None, *, swarm: bool = False) -> bool:
        # A pursuer can close another stride while the full screen is read.
        # Recovering a little health does not make that approach disappear.
        buffer = 2 if swarm and self.closing_m >= 2 else -3
        return bool(sample and sample is self.last and sample.target and
                    (self.boss_rush or (self.closing_m and math.hypot(*sample.target) - self.closing_m
                                        < self.combat_range(sample) + buffer)))

    def observe(self, sample: Reading | None, now: float) -> Reading | None:
        self.closing_m, self.boss_rush = 0., False
        self._stride = None
        continuous, self._continuous = self._continuous, False
        if sample is None:
            self._exit_direction = None
            return None
        last_change = self.changed_at
        if self.last is None or sample.tick != self.last.tick:
            self.changed_at = now
        elif now - self.changed_at > 1.5:
            self._exit_direction = None
            return None
        # A single bot process covers one run. The game's HUD can restart
        # its local counters and coordinate origin partway through that run.
        reset_target = self.last and (sample.kills + self._kill_offset < self.last.kills
                                      or sample.serial + self._serial_offset < self.last.serial)
        # A loot menu can reset the origin and active totem count without
        # resetting the kill counter. Old obstacle locations must go too.
        reset_position = self.last and sample.position == (0, 0) and (
            sample.last_totem == (0, 0) and math.hypot(*self.last.position) > 16)
        reset_casts = (self.last and sample.totems + self._totem_offset < self.last.totems
                       and (not sample.serial or sample.totems > 0))
        reset = reset_target or reset_position or reset_casts
        if self.last and (reset or self.last.zone != sample.zone):
            self._exit_direction = None
            self._pivot_origin = None
        if self._pivot_origin is not None and (
                now - self._pivot_at > 6 or math.dist(sample.position, self._pivot_origin) >= 2.5):
            self._pivot_origin = None
        if self.last and reset:
            # On the first packet of a restarted HUD the active group is
            # included again. Use it as the new baseline, not as fresh casts.
            self._totem_offset = self.last.totems - sample.totems
            if reset_target:
                self._kill_offset = self.last.kills
                self._serial_offset = self.last.serial
                # The first lock after a HUD restart can be the very same
                # scheduled boss. Retain its identity but use fresh positions.
                # A changed schedule row or a different kind is a new life.
                if (sample.serial == 1 and sample.kills == 0 and sample.zone
                        and sample.kind in ("boss", "finalBoss")
                        and (sample.zone, sample.kind, sample.bosses)
                        == (self.last.zone, self.last.kind, self.last.bosses)):
                    self._serial_offset -= 1
            self.terrain.reset()
            self.casts.clear()
            self.bypass_position = None
            self.pursued_cache = None
            self._stall_origin = None
        if self._stall_origin is not None and math.dist(sample.position, self._stall_origin) >= 2.5:
            # Leaving and coming back to the same log is a new approach.
            self._stall_origin = None
        total = max(self.last.totems if self.last else 0, sample.totems+self._totem_offset)
        if self.last is None or total > self.last.totems:
            if self.last and sample.last_gap is not None:
                self.gaps.append(sample.last_gap)
            if sample.last_totem is not None and sample.cooldown is not None:
                tx, ty = sample.last_totem
                # The two signed HUD bytes saturate beyond about 32 m.
                if max(abs(tx), abs(ty)) < 31.75:
                    self.casts.append((now, (sample.position[0]+tx, sample.position[1]+ty)))
        sample = replace(sample, totems=total,
                         kills=sample.kills+self._kill_offset, serial=sample.serial+self._serial_offset)
        if continuous and not reset and 0 <= now - last_change <= 2:
            self.closing_m, self.boss_rush = self._closing_distance(sample)
            if self.last and sample.zone == self.last.zone and sample.tick != self.last.tick:
                dx = sample.position[0] - self.last.position[0]
                dy = sample.position[1] - self.last.position[1]
                if 1.5 <= math.hypot(dx, dy) <= 2 * STEP_REACH:
                    self._stride = unit((dx, dy))
        self._continuous = True
        self.last = sample
        self.terrain.x, self.terrain.y = sample.position
        return sample

    def repeated_stall(self, sample: Reading, now: float) -> bool:
        """Record a confirmed collision, allowing brief turns and level-up menus."""
        if (self._stall_origin is None or now - self._stall_at > 12
                or math.dist(sample.position, self._stall_origin) >= 2.5):
            self._stall_origin = sample.position
            repeated = False
        elif sample.tick == self._stall_tick:
            return False
        else:
            repeated = True
        self._stall_at, self._stall_tick = now, sample.tick
        return repeated

    def short_exit(self, sample: Reading, heading: Point, now: float,
                   navigation: NavigationMemory, hazard: OrangeHazard, *, pinned: bool) -> bool:
        """Check a short opening after repeated pivots in the same small area."""
        if pinned:
            if self._pivot_origin is None:
                self._pivot_origin = sample.position
                self._pivot_count = 0
            self._pivot_count += 1
            self._pivot_at = now
        if (self._pivot_origin is None or self._pivot_count < 2 or now - self._pivot_at > 6
                or hazard.risk or hazard.melee_side or hazard.ahead_red >= .08
                or hazard.lanes[1] >= .15 or self.outward(sample, heading)):
            return False
        if sample.kind and (not sample.target or dot(sample.target, heading) >= 0):
            return False
        if navigation.avoid(heading, now, nearby_edges_only=True):
            return False
        # A normal stride plus the full screen read covers about nine metres.
        # A short tap releases W before that read. Keep at least four metres
        # clear past the tap, without shrinking the zone-edge margin.
        return not self.terrain.avoid(heading, now, short_step=True)

    def needs_totems(self, seconds: int, duration: int) -> bool:
        if self.last is None:
            return True
        # A large number of casts does not mean they are well distributed.
        # Count only distinct placement samples, including after the goal.
        if len(self.gaps) >= 3 and sum(self.gaps)/len(self.gaps) > self.spacing * 1.1:
            return True
        return (self.last.totems < self.goal and
                (self.last.totems <= self.goal * (seconds + 60) / duration
                 or (self.last.last_gap or 0) > self.spacing * 1.5))

    def chest(self, sample: Reading, heading: Point, now: float,
              budget: CacheBudget, health: float | None,
              navigation: NavigationMemory | None = None) -> CacheBearing | None:
        if sample.kind or not budget.affordable(now) or (health is not None and health < RETREAT_BELOW):
            return None
        routes = []
        for vec in (sample.cache, sample.alternate):
            if vec is None:
                continue
            # The live game uses IDs larger than the HUD's 16-bit field.
            # The same cache can also change rank from nearest to second.
            position = (sample.position[0] + vec[0], sample.position[1] + vec[1])
            if (self.bypass_position and now < self.bypass_until
                    and math.dist(self.bypass_position, position) < 1.5):
                continue
            if self._blocked(unit(vec), now, navigation):
                continue
            # Prefer a reachable chest on the way inside. Distance from
            # spawn alone is not proof that an outlying chest is unsafe.
            bearing = relative(vec, heading)
            extra = max(0., math.hypot(*position) - max(36., math.hypot(*sample.position)))
            # A sidestep often swaps nearest and alternate. Keep pursuing the
            # same physical chest only when the HUD still shows a safe route
            # and the alternative offers little improvement.
            same = (self.pursued_cache is not None and now < self.pursuit_until
                    and math.dist(self.pursued_cache, position) < 1.5)
            bonus = min(5., .2 * bearing.distance) if same and not extra else 0.
            routes.append((bearing.distance + extra - bonus, bearing, position))
        if not routes:
            return None
        _, bearing, self.pursued_cache = min(routes, key=lambda route: route[0])
        self.pursuit_until = now + 10
        return bearing

    def blocked_chest(self, sample: Reading, now: float, bearing: CacheBearing | None = None,
                      heading: Point | None = None) -> None:
        vector = sample.cache
        if bearing is not None and heading:
            x, y = heading
            vector = (x*bearing.forward - y*bearing.right, y*bearing.forward + x*bearing.right)
        if vector is not None:
            self.bypass_position = (sample.position[0] + vector[0], sample.position[1] + vector[1])
            self.bypass_until = now + 20
            self.pursued_cache = None

    def _blocked(self, direction: Point, now: float,
                 navigation: NavigationMemory | None) -> bool:
        return bool(self.terrain.avoid(direction, now) or
                    (navigation and navigation.avoid(direction, now, nearby_edges_only=True)))

    def guard(self, sample: Reading | None, heading: Point | None,
              navigation: NavigationMemory, now: float) -> Avoidance | None:
        if sample:
            danger = self.terrain.avoid(heading, now)
            if danger and danger.boundary:
                return danger
            # A newly recorded obstacle must never hide a nearby zone edge.
            return navigation.avoid(heading, now, nearby_edges_only=True) or danger
        return navigation.avoid(heading, now, nearby_edges_only=self.recent(now))

    def recent(self, now: float) -> bool:
        # A single missing HUD packet at launch should not initiate a long
        # old minimap detour. No position from that packet is used to steer.
        return self.last is not None and now - self.changed_at < 3

    @staticmethod
    def quick_retreat(sample: Reading | None, previous_hp: float | None,
                      hp: float | None) -> bool:
        if hp is None:
            return False
        # A pack of ordinary enemies has no locked ZoneGuide target.
        if rapid_loss(previous_hp, hp) or (previous_hp is not None and hp < RETREAT_BELOW <= previous_hp):
            return True
        return bool(sample and sample.target and hp < RETREAT_BELOW
                    and math.hypot(*sample.target) < 10)

    @staticmethod
    def outward(sample: Reading, heading: Point) -> bool:
        x, y = sample.position
        return (dot(sample.position, heading) >= 0
                and math.hypot(x + STEP_REACH*heading[0], y + STEP_REACH*heading[1]) > 43)

    @staticmethod
    def roam_turn(sample: Reading, heading: Point) -> str | None:
        # This is a preference while wandering, not a collision. A short
        # walking turn must never start a multi-step boundary recovery.
        x, y = sample.position
        home = relative((-x, -y), heading)
        if Guide.outward(sample, heading):
            return "A" if home.right < 0 else "D"
        return None

    def rear_blocked(self, sample: Reading | None, heading: Point | None,
                     navigation: NavigationMemory, now: float) -> bool:
        if heading is None:
            return False
        rear = -heading[0], -heading[1]
        if sample and sample.target:
            foe = relative(sample.target, rear)
            if foe.distance < 18 and foe.forward > 0 and abs(foe.right) < 9:
                return True
        return self.guard(sample, rear, navigation, now) is not None

    def totem_centre(self, sample: Reading, now: float) -> Point | None:
        """Local centre biased towards the latest totem, in player coordinates."""
        if sample.last_totem is None or sample.cooldown is None:
            return None
        tx, ty = sample.last_totem
        if max(abs(tx), abs(ty)) >= 31.75:
            return None
        # Ignore distant or old casts after a long chase. Each fresh
        # reading remains authoritative, even if an earlier cast was missed.
        x, y, weight = 2*tx, 2*ty, 2
        for at, (cx, cy) in self.casts:
            dx, dy = cx - sample.position[0], cy - sample.position[1]
            if 0 <= now-at <= 6 and .5 < math.hypot(dx-tx, dy-ty) <= 2*self.spacing:
                x, y, weight = x+dx, y+dy, weight+1
        return x/weight, y/weight

    def can_circle(self, sample: Reading, now: float, navigation: NavigationMemory) -> bool:
        """Only continue a walking circle on clear ground near the casts."""
        if sample.kind or sample.target or math.hypot(*sample.position) > 34:
            return False
        centre = self.totem_centre(sample, now)
        if centre is None or math.hypot(*centre) > 1.2 * self.spacing:
            return False
        return not any(self._blocked(path, now, navigation) for path in ARCS)

    def _spacing_path(self, sample: Reading, heading: Point, now: float) -> Point | None:
        """Keep circling inside the recent casts, including between cooldowns."""
        centre = self.totem_centre(sample, now)
        if centre is None:
            return None
        distance = math.hypot(*centre)
        if distance < .5:
            # Start a curve instead of running straight out of a fresh cast.
            hx, hy = heading
            return .6*hx - .8*self.orbit*hy, .6*hy + .8*self.orbit*hx
        x, y = unit(centre)
        # Aim the end of the next stride at the desired radius. A purely
        # tangential stride would increase distance on every frame.
        stride = min(self.spacing, 5.)
        radius = self.spacing if sample.cooldown <= 1.2 else .85 * self.spacing
        inward = (distance**2 + stride**2 - radius**2) / (2 * distance * stride)
        inward = max(-.55, min(.92, inward))
        side = math.sqrt(1 - inward**2)
        tangent = -y*heading[0] + x*heading[1]
        if tangent < -.1 or (abs(tangent) <= .1 and self.orbit < 0):
            side = -side
        return inward*x - side*y, inward*y + side*x

    def course(self, sample: Reading, heading: Point, now: float,
               retreating: bool = False, escape: bool = False, *,
               navigation: NavigationMemory | None = None,
               hazard: OrangeHazard = OrangeHazard(), regroup: bool = False,
               swarm: bool = False, wall_side: str | None = None,
               skirt_totems: bool = False) -> CacheBearing | None:
        """Choose a reachable arc without switching the locked enemy."""
        distance = math.hypot(*sample.target) if sample.target else 0
        enemy = unit(sample.target) if distance else None
        desired = self.combat_range(sample)
        projected = distance - (self.closing_m if sample is self.last else 0.)
        breakout = swarm or (sample is self.last and self.boss_rush)
        if breakout and projected > desired + 2 * STEP_REACH:
            # Keep the target lock. A distant guardian on the inside must
            # not veto every inward escape from enemies already in melee.
            enemy = None
        if not breakout or now >= self._exit_until:
            self._exit_direction = None
        urgent = (breakout or retreating or escape or hazard.risk or hazard.melee_side is not None
                  or (enemy is not None and projected < desired - 3))
        regroup = (regroup and escape and not breakout and not retreating and not wall_side
                   and not hazard.risk and not hazard.melee_side
                   and sample.last_totem is not None and math.hypot(*sample.last_totem) <= 2.5 * self.spacing
                   and not self.outward(sample, heading) and (not enemy or projected >= desired + 2))
        # During a long escape keep an open diagonal on the totem side.
        # Only bend the route after the first burst and a clear interval.
        # Even then, never reverse through the pursuing enemies.
        clear_arc = (breakout and not self.boss_rush and not wall_side and not retreating
                     and not (hazard.risk or hazard.melee_side or hazard.crowded_side)
                     and hazard.ahead_red < .08 and max(hazard.lanes) < .15
                     and sample.last_totem is not None
                     and .5 <= math.hypot(*sample.last_totem) <= 6 * self.spacing
                     and (not enemy or projected >= desired + 2))
        spacing = self._spacing_path(sample, heading, now) if not urgent or regroup or clear_arc else None
        home = unit((-sample.position[0], -sample.position[1]))
        # This is a soft bias for *all* routes, not a fictional map boundary.
        # Near the outside it is cheaper to kite sideways than to keep
        # extending an outward run until a chat warning appears.
        bias = max(0., min(1., (math.hypot(*sample.position) - 30) / 14))
        # A camera turn can make the chasing pack look like the shortest
        # route home. Compare exits with the last measured stride as well.
        stride = (self._stride if breakout and sample is self.last
                  and not wall_side and not hazard.risk else None)
        flank = hazard.melee_side or (hazard.crowded_side if breakout else None)
        busy_side = {"left": -1, "right": 1}.get(flank, 0)
        radial = 0.
        if enemy:
            x, y = enemy
            if urgent:
                preferred = (-x, -y)
            else:
                radial = max(-1., min(1., (projected - desired) / 5))
                side = self.orbit * math.sqrt(1 - radial**2)
                preferred = (radial*x - side*y, radial*y + side*x)
        elif hazard.melee_side == "both":
            preferred = heading
        elif hazard.risk or flank:
            # With no unit bearing, immediately arc to the clearer flank.
            side = 1 if hazard.safer_turn() == "D" else -1
            if busy_side and not hazard.risk:
                side = -busy_side
            preferred = unit((heading[0] - 2*side*heading[1], heading[1] + 2*side*heading[0]))
        elif self.outward(sample, heading):
            preferred = home
        elif escape or breakout:
            # Keep the new heading after clearing a pack. Turning another
            # 45 degrees on each frame eventually leads back into the pack.
            preferred = heading
        elif spacing and not sample.kind:
            preferred = spacing
        else:
            return None

        # A narrow opening between a wall and a pack can be straight ahead,
        # between two of the arcs around the locked enemy.
        wall = (1 if wall_side == "right" else -1) if wall_side and urgent else 0
        px, py = preferred
        paths = [(px*c - py*s, py*c + px*s) for c, s in ARCS]
        # A distant target on the inside can otherwise force a stationary
        # U-turn when a pack blocks the lane near the edge. Allow a moving
        # diagonal only if a full stride preserves the combat buffer.
        cross_pack = (breakout and hazard.melee_ahead and not hazard.risk
                      and enemy is not None and projected >= desired + .8 * STEP_REACH
                      and self.outward(sample, heading))
        # Avoid spending the next screen read walking farther up a bank
        # with a pack behind us. A tangent must still clear the locked foe.
        near_rim = (breakout and enemy is not None and self.outward(sample, heading)
                    and not (wall or flank or hazard.risk or hazard.ahead_red >= .08)
                    and max(hazard.lanes) < .15)
        if wall or cross_pack or (clear_arc and skirt_totems) or (breakout and busy_side and not hazard.risk):
            paths.extend((heading[0]*c - heading[1]*s, heading[1]*c + heading[0]*s)
                         for c, s in ARCS if c >= 0 and s*wall <= 0)
        if self._exit_direction:
            paths.append(self._exit_direction)
        best, best_score = None, (False, -math.inf)
        for path in paths:
            view = relative(path, heading)
            if wall and view.right * wall > 1e-6:
                continue
            diagonal = (cross_pack and .1 <= view.forward <= .6
                        and not self.outward(sample, path)
                        and hazard.lanes[0 if view.right < 0 else 2] < hazard.lanes[1]
                        and projected - STEP_REACH * dot(path, enemy) >= desired)
            if enemy and urgent and dot(path, enemy) > 1e-6 and not diagonal:
                continue
            if self._blocked(path, now, navigation):
                continue
            score = dot(path, preferred)
            if wall:
                # Pass a flanking mob through the gap instead of turning
                # into it. Otherwise peel away from the wall early.
                pinched = hazard.melee_side == ("left" if wall > 0 else "right")
                score += 2 * view.forward if pinched else .9 * abs(view.right)
            if regroup and spacing:
                # Still escaping. Bend toward recent totems, never double
                # back into a pack or close the gap to a locked opponent.
                if dot(path, heading) >= -1e-6 and not self.outward(sample, path):
                    score += 1.8 * (1 + dot(path, spacing))
            if (clear_arc and spacing and view.forward >= .49 and not self.outward(sample, path)
                    and (not stride or dot(path, stride) >= 0)):
                # Favour the totem side even during a long chase when the
                # locked opponent is more than one full stride beyond reach.
                weight = 2.4 if skirt_totems else .85 if projected >= desired + STEP_REACH else .12
                score += weight * (1 + dot(path, spacing))
            # Do not let a turn back to the centre send us into a boss.
            if enemy and not urgent:
                approach = dot(path, enemy)
                if projected < desired + 2 and approach > .4:
                    continue
                score -= abs(approach - radial)
                if spacing and desired - 2 <= projected <= desired + 5:
                    # Keep fighting the same unit on the totem side of
                    # its orbit, without closing into melee range.
                    score += 2.5 * dot(path, spacing)
                elif spacing and desired + 5 < projected <= desired + STEP_REACH and approach >= 0:
                    score += 2 * dot(path, spacing)
            inward = dot(path, home)
            score += bias * ((1.7 if urgent else 2.5) * inward + min(0., inward))
            if near_rim and inward < 0:
                # Prefer even a short pivot when walking straight outwards
                # would leave no room to evade the next hit.
                score -= 2 + 3 * abs(inward)
            if urgent and enemy:
                # With a boss on the inside, both tangents can be safe.
                # Prefer continuing past it to turning back through the pack.
                score += .4 * min(0., dot(path, heading))
            if hazard.risk:
                left = hazard.left + 1.5*hazard.near_left
                right = hazard.right + 1.5*hazard.near_right
                exposure = left if view.right < 0 else right
                if breakout:
                    # Fire on both sides must not force a straight path into
                    # the middle of a swarm. Compare the two exits instead.
                    exposure -= min(left, right)
                score -= 2 * (abs(view.right)*exposure + max(0., view.forward)*hazard.ahead_red)
                score += .5 * abs(view.right) + .25 * view.forward
            if breakout:
                left, centre, right = hazard.lanes
                heat = left if view.right < 0 else right
                score -= 4 * (max(0., view.forward) * centre + abs(view.right) * heat)
                # Break the line of a charge. Favour a moving diagonal and
                # avoid a turn back through the enemies behind the player.
                score -= 2 * max(0., -view.forward)
                if view.forward < 0:
                    # _steer must stop and rotate for a turn over 90 degrees.
                    # Prefer an open moving exit when the scores are close.
                    score -= .9
                if stride:
                    score -= 3 * max(0., -dot(path, stride))
                if self._exit_direction and not (hazard.risk or flank or wall):
                    # Preserve a short world-space line while the view is
                    # clear. Fresh threats must outweigh the previous exit.
                    score += 1.5 * dot(path, self._exit_direction)
                elif enemy or hazard.risk:
                    score += 1.35 * abs(view.right) * max(0., view.forward)
                elif not hazard.melee_side:
                    # The target can vanish behind a dense pack while its
                    # warning is still active. Continue through an open
                    # diagonal instead of running straight down its lane.
                    score += .8 * abs(view.right) * max(0., view.forward)
                if self.outward(sample, path):
                    score -= 1.6
            if hazard.melee_side:
                # The locked boss can be behind us while a different enemy
                # closes in from a flank. Never turn through a known boundary.
                if hazard.melee_side == "both":
                    if hazard.ahead_red < .10 and hazard.lanes[1] < .20:
                        score -= 2 * abs(view.right)
                elif hazard.melee_ahead:
                    score -= 2 * max(0., view.forward)
                else:
                    toward = view.right if hazard.melee_side == "right" else -view.right
                    score -= 1.5 * max(0., toward)
            # Prefer a moving exit past an occupied flank to a U-turn into
            # the group. Mapped barriers and the locked enemy were filtered
            # above. Never downgrade a ground warning to follow this hint.
            clear_exit = (breakout and busy_side != 0 and not hazard.risk
                          and hazard.ahead_red < .10 and hazard.lanes[1] < .20
                          and view.forward >= -1e-6 and view.right * busy_side <= 1e-6)
            rank = (clear_exit or diagonal, score)
            if rank > best_score:
                best, best_score = path, rank
        if best is None:
            self._exit_direction = None
            return None
        if breakout and sample is self.last and (not self._exit_direction or
                                                 dot(best, self._exit_direction) < .7):
            self._exit_direction = best
            self._exit_until = now + 1.8
        if enemy and not urgent:
            tangent = -enemy[1]*best[0] + enemy[0]*best[1]
            if abs(tangent) > .2:
                self.orbit = 1 if tangent > 0 else -1
        return relative(best, heading)
