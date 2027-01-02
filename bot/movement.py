"""Timed movement independent of OCR latency, with boundary recovery."""

from __future__ import annotations

import math
import time

import numpy as np

from bot.buildings import BuildingEstimate
from bot.hazards import OrangeHazard, RESUME_AT, RETREAT_BELOW
from bot.keyboard import GameKeyboard, VK
from bot.minimap import CacheBearing
from bot.obstacles import Avoidance
from bot.river import RiverEscape
from bot.terrain import WaterEstimate
from bot.window import game_is_foreground


class Movement:
    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.boundary_pending = False
        self.boundary_phase = 0
        self.boundary_attempts = 0
        self.boundary_turn = "D"
        self.boundary_escape_steps = 0
        self.boundary_target: tuple[float, float] | None = None
        self.boundary_turn_steps = 0
        self.boundary_safety_until = float("-inf")
        self.memory_avoidance: Avoidance | None = None
        self.obstacle_pending = False
        self.obstacle_forced_turn: str | None = None
        self.obstacle_phase = 0
        self.obstacle_attempts = 0
        self.obstacle_routes = 0
        self.obstacle_retries = 0
        self.obstacle_turn = "D"
        self.obstacle_steps = 0
        self.obstacle_last_at = float("-inf")
        self.last_jump_at = float("-inf")
        self.visual_turn: str | None = None
        self.visual_until = float("-inf")
        self.visual_steps = 0
        self.pass_until = float("-inf")
        self.shore_direction: str | None = None
        self.shore_escape_until = float("-inf")
        self.shore_turn_needed = False
        self.water_attempts = 0
        self.best_underfoot = float("inf")
        self.avoid_cache_until = float("-inf")
        self.last_cache_key: str | None = None
        self.cache_best_distance = float("inf")
        self.cache_progress_at = time.monotonic()
        self.cache_detours = 0
        self.roam_phase = 0
        self.roam_phase_since = time.monotonic()
        self.walked_forward = False
        self.inside = False
        self.retracing = False
        self.exit_scans = 0
        self.river = RiverEscape()
        self.foe_active = False
        self.foe_phase = 0
        self.boss_scan_phase = 0
        self.orange_phase: str | None = None
        self.orange_phase_at = float("-inf")
        self.orange_direction = "D"
        self.orange_last_exposure = 0.0
        self.orange_clear_frames = 0
        self.orange_blocked_at = float("-inf")
        self.orange_blocked_retries = 0
        self.retreating = False
        self.retreat_turn_at = float("-inf")
        self.retreat_reverse_until = float("-inf")
        self.totem_turn: str | None = None

    @property
    def orange_escaping(self) -> bool:
        return self.orange_phase is not None

    def interrupt_cache_seek(self) -> None:
        """A level-up or treasure menu pauses navigation, not a chest pursuit."""
        self.cache_best_distance = float("inf")
        self.cache_progress_at = time.monotonic()
        self.cache_detours = 0

    def _wait(self, keyboard: GameKeyboard, seconds: float) -> str | None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if keyboard.stop_requested():
                keyboard.release_all()
                return "stop"
            if not game_is_foreground(self.hwnd):
                keyboard.release_all()
                return "focus_lost"
            time.sleep(max(0.0, min(0.05, deadline - time.monotonic())))
        return None

    def _pulse(self, keyboard: GameKeyboard, key: str | tuple[str, ...], seconds: float, action: str) -> str:
        keys = (key,) if isinstance(key, str) else key
        keyboard.release_all()
        for name in keys:
            keyboard.hold(VK[name])
        try:
            return self._wait(keyboard, seconds) or action
        finally:
            for name in reversed(keys):
                keyboard.release(VK[name])

    def _moving_pulse(self, keyboard: GameKeyboard, turn: str | None,
                      seconds: float, action: str) -> str:
        """Keep walking through the next screenshot while spells auto-cast."""
        keyboard.release_all()
        keyboard.hold(VK["W"])
        if turn is not None:
            keyboard.hold(VK[turn])
        try:
            return self._wait(keyboard, seconds) or action
        finally:
            if turn is not None and action != "totem_orbit":
                keyboard.release(VK[turn])

    def _escape_label(self, action: str) -> str:
        return f"memory_avoid_{action}" if self.memory_avoidance else f"boundary_{action}"

    @staticmethod
    def _pivot_seconds(course: CacheBearing) -> float:
        # A route behind the camera takes several short turns. Cover up to
        # a quarter turn before rechecking, without walking into the hazard.
        angle = abs(math.atan2(course.right, course.forward))
        return min(.5, max(.16, angle / math.pi))

    def _steer(self, keyboard: GameKeyboard, course: CacheBearing, action: str,
               can_backtrack: bool) -> str:
        """Turn in short steps, keeping off the forward key when facing danger."""
        angle = math.atan2(course.right, course.forward)
        turn = "D" if angle >= 0 else "A"
        if action == "totem_spacing" and abs(angle) > math.radians(65):
            # Walk the curve, never reverse through the mobs at the old cast.
            self.walked_forward = True
            return self._moving_pulse(keyboard, turn, min(.6, abs(angle)/math.radians(180)), action)
        if abs(angle) > math.radians(90):
            keys = ("S", turn) if can_backtrack else turn
            duration = .4 if can_backtrack and action == "critical_retreat_range" else .32
            if not can_backtrack and action in ("attack_escape", "orange_route", "critical_retreat_range"):
                duration = self._pivot_seconds(course)
            return self._pulse(keyboard, keys, duration, action)
        self.walked_forward = True
        if abs(angle) < math.radians(14):
            return self._moving_pulse(keyboard, None, .26, action)
        return self._moving_pulse(keyboard, turn, min(.32, abs(angle)/math.radians(180)), action)

    def _leave_building(self, keyboard: GameKeyboard, building: BuildingEstimate) -> str:
        self.shore_direction = None
        self.shore_turn_needed = False
        if not self.inside:
            self.inside = True
            self.exit_scans = 0
            # If we just crossed the threshold, immediately undo that step.
            if self.walked_forward:
                self.retracing = True
                return self._pulse(keyboard, "S", .95, "building_retrace")
        self.retracing = False
        if building.exit_x is None:
            self.exit_scans += 1
            # Change viewpoint if a wall or the character hides the doorway.
            if self.exit_scans % 10 == 0:
                return self._pulse(keyboard, "S", .5, "building_reposition")
            return self._pulse(keyboard, "D", .26, "building_search")
        self.exit_scans = 0
        offset = building.exit_x - .5
        if abs(offset) > .12:
            turn = "A" if offset < 0 else "D"
            return self._pulse(keyboard, turn, .68 * abs(offset), "building_align")
        return self._pulse(keyboard, "W", .65, "building_exit")

    def step(self, keyboard: GameKeyboard, boundary_message: bool, water: WaterEstimate,
             cache: CacheBearing | None, building: BuildingEstimate = BuildingEstimate(),
             inland: float | None = None, terrain: np.ndarray | None = None,
             focus_enemy: bool = False, boss_due: bool = False,
             boss_visible: bool = False, orange: OrangeHazard = OrangeHazard(),
             health: float | None = None, obstacle_stall: bool = False,
             water_stall: bool = False, blocked_turn: str | None = None,
             heading: tuple[float, float] | None = None,
             avoidance: Avoidance | None = None, course: CacheBearing | None = None,
             rear_blocked: bool = False, guided: bool = False,
             lair: CacheBearing | None = None, escape: bool = False,
             roam_turn: str | None = None, outward: bool = False,
             repeated_stall: bool = False, near_totems: bool = False,
             preview_stall: bool = False, short_exit: bool = False) -> str:
        now = time.monotonic()
        previous_turn, self.totem_turn = self.totem_turn, None
        follow_reverse = now < self.retreat_reverse_until
        self.retreat_reverse_until = float("-inf")
        # A retreat decision must survive repeated ground warnings. Those
        # warnings can otherwise keep returning before the health branch runs.
        if health is not None and health >= RESUME_AT:
            if self.retreating:
                self.retreat_turn_at = float("-inf")
            self.retreating = False
        elif health is not None and health < RETREAT_BELOW:
            self.retreating = True
        if obstacle_stall and self.boundary_phase == 4 and not boundary_message:
            # A ruin or tree can block an otherwise valid edge escape. Stop
            # repeating the same boundary turn and route around that object.
            self.boundary_phase = 0
            self.boundary_pending = False
            self.memory_avoidance = None
            self.obstacle_pending = True
            self.obstacle_forced_turn = "A" if self.boundary_turn == "D" else "D"
        if (boundary_message or building.inside or building.turn_away or water.risk
                or water.surrounded or self.river.active or inland is not None
                or self.shore_direction is not None or orange.risk
                or self.orange_phase is not None):
            self.obstacle_pending = False
            self.obstacle_forced_turn = None
            self.obstacle_phase = 0
        elif obstacle_stall and self.obstacle_phase in (0, 3, 5):
            self.obstacle_pending = True
        elif (blocked_turn in ("A", "D")
              and (self.obstacle_phase == 0
                   or (self.obstacle_phase == 5 and self.obstacle_steps == 0))
              and not boundary_message and not self.boundary_pending
              and self.boundary_phase == 0):
            self.obstacle_pending = True
            self.obstacle_forced_turn = blocked_turn
            self.obstacle_phase = 0
        if (boundary_message and (self.boundary_phase in (0, 4)
                                  or self.memory_avoidance is not None) and not
                (building.inside or building.turn_away or water.risk or water.surrounded
                 or self.river.active or inland is not None or self.shore_direction is not None)):
            self.boundary_pending = True
        if self.orange_phase is not None and not orange.risk and now - self.orange_phase_at > 4:
            self.orange_phase = None
        if building.inside:
            self.boundary_pending = False
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.orange_phase = None
            if self.river.active:
                self.river = RiverEscape()
            return self._leave_building(keyboard, building)
        walked_forward = self.walked_forward
        self.walked_forward = False
        turn_away = building.turn_away or ("D" if self.retracing else None)
        self.retracing = False
        if self.inside or building.turn_away:
            self.inside = False
            self.cache_best_distance = float("inf")
            self.roam_phase_since = time.monotonic()
            self.avoid_cache_until = max(self.avoid_cache_until, self.roam_phase_since + 12)
            self.roam_phase = 0
        if water.surrounded or self.river.active:
            self.boundary_pending = False
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.orange_phase = None
            self.shore_direction = None
            self.shore_turn_needed = False
            self.cache_best_distance = float("inf")
            self.roam_phase_since = time.monotonic()
            self.avoid_cache_until = self.roam_phase_since + 20
            action = self.river.plan(water, inland, terrain, turn_away, walked_forward)
            if action is not None:
                self.walked_forward = action.key == "W"
                return self._pulse(keyboard, *action)
            self.river = RiverEscape()
        if turn_away and not water.risk:
            self.boundary_pending = False
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.orange_phase = None
            self.shore_direction = None
            self.shore_turn_needed = False
            return self._pulse(keyboard, turn_away, .68, "building_avoidance")
        if water_stall and (water.risk or (inland is not None and abs(inland) > 35)):
            # Repeated sideways corrections at the same spot can pin us
            # against a rock beside the river. Leave that spot before trying
            # to align with the bank again; never walk forward into the water.
            self.shore_direction = None
            self.shore_turn_needed = False
            self.cache_best_distance = float("inf")
            self.avoid_cache_until = max(self.avoid_cache_until, now + 12)
            return self._pulse(keyboard, "S", .55, "bank_retrace")
        if self.shore_turn_needed and self.shore_direction:
            # Do not advance back towards the river after a successful retreat.
            self.shore_turn_needed = False
            return self._pulse(keyboard, self.shore_direction, .45, "water_avoidance")
        if water.risk:
            self.boundary_pending = False
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.orange_phase = None
            now = time.monotonic()
            self.cache_best_distance = float("inf")
            self.avoid_cache_until = now + 20
            self.shore_escape_until = now + 8
            if self.shore_direction is None:
                self.shore_direction = "A" if water.left <= water.right else "D"
                self.best_underfoot = water.underfoot
                self.water_attempts = 0
                if walked_forward:
                    self.shore_turn_needed = True
                    return self._pulse(keyboard, "S", .5, "water_retrace")
            elif water.underfoot < self.best_underfoot - .08:
                self.best_underfoot = water.underfoot
                self.water_attempts = 0
            else:
                self.water_attempts += 1
                if self.water_attempts >= 3:
                    self.shore_direction = "D" if self.shore_direction == "A" else "A"
                    self.water_attempts = 0
            return self._pulse(keyboard, self.shore_direction, .45, "water_avoidance")
        # A tree or a spell can hide the water from the camera. Steer away
        # from a nearby river before considering a cache or the roam timer.
        if inland is not None:
            self.boundary_pending = False
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.orange_phase = None
            self.roam_phase_since = time.monotonic()
            self.cache_best_distance = float("inf")
            self.avoid_cache_until = max(self.avoid_cache_until, self.roam_phase_since + 8)
            if abs(inland) > 35:
                side = "D" if inland > 0 else "A"
                return self._pulse(keyboard, side,
                                   min(.4, max(.1, abs(inland) / 300)), "bank_turn")
        if self.shore_direction is not None and time.monotonic() < self.shore_escape_until:
            self.boundary_pending = False
            self.boundary_phase = 0
            # A/D rotate the camera. Continuing to hold them on dry ground
            # can bring the river back into view and restart the same turn.
            if water.ahead > .32 or water.underfoot > .25:
                return self._pulse(keyboard, self.shore_direction, .26, "shore_scan")
            self.walked_forward = True
            self.shore_direction = None
            self.roam_phase_since = time.monotonic()
            return self._pulse(keyboard, "W", .45, "shore_escape")
        self.shore_direction = None
        under_attack = escape or self.retreating or orange.risk
        if (short_exit and guided and heading and not (building.wall_side or building.obstacle_turn
                or inland is not None or outward or boundary_message or self.boundary_pending
                or self.boundary_phase or (avoidance and avoidance.boundary)
                or self.obstacle_pending or self.obstacle_phase or obstacle_stall
                or orange.risk or orange.melee_side or self.orange_phase == "blocked_turn")):
            # Walk into the checked opening only briefly. Release before the
            # next capture instead of walking through an entire OCR pass.
            self.visual_turn = None
            self.visual_steps = 0
            self.walked_forward = True
            return self._pulse(keyboard, "W", .24, "obstacle_exit")
        wall_turn = None
        if building.wall_side and (under_attack or building.obstacle_turn or preview_stall):
            wall_turn = "A" if building.wall_side == "right" else "D"
        if (preview_stall and (building.obstacle_turn or wall_turn)
                and not (self.boundary_pending or self.boundary_phase or self.obstacle_pending)):
            # A series of small alternating turns can leave us facing the
            # same trunk. Turn farther once, then check the new view before
            # moving. Never reverse into a pack or jump towards an edge.
            self.visual_turn = wall_turn or self.visual_turn or building.obstacle_turn
            self.visual_steps, self.visual_until = 0, now + 2.5
            self.cache_best_distance = float("inf")
            return self._pulse(keyboard, self.visual_turn, .55, "obstacle_reorient")
        # A flank can be blocked even before the obstacle reaches the
        # centre. If no course clears both the pack and the wall, rotate
        # and recheck instead of walking into either one.
        if (wall_turn and not building.obstacle_turn and not obstacle_stall
                and not (self.boundary_pending or self.boundary_phase or avoidance)
                and (course is None or (course.right if wall_turn == "A" else -course.right) > 1e-6)):
            self.visual_turn, self.visual_until = wall_turn, now + 1
            return self._pulse(keyboard, wall_turn, .25, "obstacle_preview")
        if (obstacle_stall and repeated_stall and guided and heading is not None
                and now - self.last_jump_at >= 10 and self.obstacle_pending
                and not (boundary_message or self.boundary_pending or self.boundary_phase
                         or now < self.boundary_safety_until or outward
                         or (avoidance and avoidance.boundary)
                         or building.obstacle_turn or inland is not None
                         or orange.risk or self.orange_escaping or escape
                         or self.retreating or focus_enemy or boss_visible)):
            # A low log can pin the player even after backing up and
            # turning. Jump once, release both keys and recheck position
            # before continuing. A failed jump falls back to the detour.
            self.last_jump_at = self.obstacle_last_at = now
            self.obstacle_attempts += 1
            self.obstacle_pending = False
            self.obstacle_forced_turn = None
            self.obstacle_phase = 0
            self.walked_forward = True
            return self._pulse(keyboard, ("W", "SPACE"), .45, "obstacle_jump")
        if (building.obstacle_turn and not obstacle_stall and not self.boundary_pending
                and self.boundary_phase not in (1, 2) and self.obstacle_phase not in (1, 2)
                and not self.obstacle_pending and self.orange_phase != "blocked_turn"
                and inland is None):
            # Stop pushing into a visible post even when the previous input
            # came from a fast dodge. Commit to one side across camera turns.
            if now > self.visual_until or self.visual_turn is None:
                self.visual_steps = 0
                self.visual_turn = building.obstacle_turn
            if wall_turn:
                # Only rotate here. The next step checks the remembered
                # boundary again before walking on the new heading.
                self.visual_turn = wall_turn
            elif avoidance and avoidance.boundary and heading:
                cross = heading[0]*avoidance.heading[1] - heading[1]*avoidance.heading[0]
                if abs(cross) > .15:
                    self.visual_turn = "D" if cross > 0 else "A"
            elif (under_attack and course and abs(course.right) > .45
                  and (self.visual_steps == 0 or orange.melee_side or avoidance)):
                self.visual_turn = "D" if course.right > 0 else "A"
            elif under_attack and orange.melee_side in ("left", "right"):
                self.visual_turn = "A" if orange.melee_side == "right" else "D"
            self.visual_until = now + 2.5
            self.visual_steps += 1
            self.cache_best_distance = float("inf")
            self.roam_phase_since = now
            if (self.visual_steps == 1 and guided and walked_forward
                    and (orange.risk or escape or self.retreating) and not rear_blocked):
                # When a ground effect covers the base of a wall, gain
                # clearance immediately rather than just turning on the spot.
                return self._pulse(keyboard, ("S", self.visual_turn), .32, "obstacle_clearance")
            if self.visual_steps == 3 and not rear_blocked and not avoidance:
                return self._pulse(keyboard, ("S", self.visual_turn), .32, "obstacle_clearance")
            if self.visual_steps >= 4 and not wall_turn:
                # A repeating view can also be a false detection. Never
                # turn indefinitely on a static screen.
                self.visual_turn = None
            else:
                duration = .25 if wall_turn else .36
                if (guided and under_attack and rear_blocked and course and wall_turn
                        and course.right * (1 if wall_turn == "D" else -1) > 0):
                    # The far side of the opening may be behind the camera.
                    # Pivot toward it once, then inspect the lane before W.
                    duration = max(duration, self._pivot_seconds(course))
                return self._pulse(keyboard, self.visual_turn, duration, "obstacle_preview")
        elif not building.obstacle_turn:
            if self.visual_turn and now <= self.visual_until:
                # Move past the post on the clear side before a cache or
                # the previous cast can pull us straight back towards it.
                self.pass_until = now + 1.6
            self.visual_turn = None
        if obstacle_stall and (orange.risk or self.orange_phase is not None):
            # Turning while holding W does not escape a wall. Back off and
            # retry on another heading even when a boss warning covers it.
            self.orange_blocked_retries = (self.orange_blocked_retries + 1
                                           if now - self.orange_blocked_at < 10 else 1)
            self.orange_blocked_at = now
            safer = orange.safer_turn()
            self.orange_direction = ("A" if safer == "D" else "D") if (
                self.orange_blocked_retries % 2 == 0) else safer
            if wall_turn:
                self.orange_direction = wall_turn
            elif guided and course and abs(course.right) > .1:
                # The guide has already excluded the newly blocked approach,
                # the locked enemy and known boundaries.
                self.orange_direction = "D" if course.right > 0 else "A"
            self.orange_phase = "blocked_turn"
            self.orange_phase_at = now
            self.orange_clear_frames = 0
            self.cache_best_distance = float("inf")
            if rear_blocked:
                self.orange_phase = "escape"
                return self._pulse(keyboard, self.orange_direction, .45, "orange_blocked_turn")
            return self._pulse(keyboard, "S", .7, "orange_blocked_retrace")
        if self.orange_phase == "blocked_turn":
            # A forward turn still presses into a mountain or wall. Rotate
            # clear of the obstacle before moving away from the red attack.
            self.orange_phase = "escape"
            self.orange_phase_at = now
            return self._pulse(keyboard, self.orange_direction, .55,
                               "orange_blocked_turn")
        if orange.risk and heading is not None and (avoidance or self.boundary_pending):
            hx, hy = heading
            x, y = avoidance.heading if avoidance else (-hx, -hy)
            self.orange_phase = "escape"
            self.orange_phase_at = now
            self.orange_clear_frames = 0
            self.cache_best_distance = float("inf")
            if guided and course and avoidance and not self.boundary_pending:
                # The escape vector has already been checked against this
                # edge and the enemy. Clear the blocked heading first.
                turn = "D" if course.right > 0 else "A"
                if course.forward < -.7 and walked_forward and not rear_blocked:
                    return self._pulse(keyboard, ("S", turn), .3, "orange_inland")
                return self._pulse(keyboard, turn, self._pivot_seconds(course), "orange_inland")
            return self._steer(keyboard, CacheBearing(1, hx*x+hy*y, hx*y-hy*x),
                               "orange_inland", walked_forward and not rear_blocked)
        if orange.risk and guided and course is not None:
            # In particular, do not tap S into a pack when already running
            # away from it. Both the fast and full frame use the same path.
            self.orange_phase = "escape"
            self.orange_phase_at = now
            self.orange_clear_frames = 0
            self.cache_best_distance = float("inf")
            return self._steer(keyboard, course, "orange_route", walked_forward and not rear_blocked)
        if orange.risk:
            edge_turn = (blocked_turn if
                         (self.boundary_pending or self.boundary_phase)
                         and blocked_turn in ("A", "D") else None)
            new_hazard = self.orange_phase is None
            exposure = max(orange.underfoot, orange.near_left, orange.near_right, orange.ahead_red)
            worsened = self.orange_phase == "escape" and exposure > self.orange_last_exposure + .18
            self.orange_last_exposure = exposure
            self.orange_clear_frames = 0
            self.orange_phase_at = now
            self.cache_best_distance = float("inf")
            if (new_hazard and walked_forward and not rear_blocked
                    and orange.underfoot >= .27 and edge_turn is None):
                self.orange_direction = orange.safer_turn()
                self.orange_phase = "backtracked"
                return self._pulse(keyboard, "S", .35, "orange_retrace")
            if (new_hazard or self.orange_phase == "backtracked" or worsened
                    or orange.underfoot >= .45 or edge_turn is not None):
                self.orange_direction = edge_turn or orange.safer_turn()
                self.orange_phase = "escape"
                self.walked_forward = True
                return self._moving_pulse(keyboard, self.orange_direction, .35, "orange_evade")
            self.orange_phase = "escape"
            self.walked_forward = True
            return self._moving_pulse(keyboard, None, .45, "orange_escape")
        if self.orange_phase is not None:
            if self.boundary_pending or self.boundary_phase or avoidance or course or escape:
                self.orange_phase = None
            else:
                self.orange_clear_frames += 1
                if self.orange_clear_frames <= 4:
                    self.walked_forward = True
                    if self.orange_phase == "backtracked":
                        self.orange_phase = "escape"
                        return self._moving_pulse(keyboard, self.orange_direction, .35, "orange_evade")
                    return self._moving_pulse(keyboard, None, .4, "orange_clear")
                self.orange_phase = None
        if self.boundary_pending and (self.boundary_phase in (0, 4)
                                      or self.memory_avoidance is not None):
            self.boundary_pending = False
            self.memory_avoidance = None
            self.boundary_attempts += 1
            self.boundary_turn = (blocked_turn if blocked_turn in ("A", "D") else
                                  "D" if self.boundary_attempts % 2 else "A")
            self.boundary_target = (-heading[0], -heading[1]) if heading is not None else None
            self.boundary_turn_steps = 0
            self.boundary_escape_steps = 4 if guided else 12
            self.boundary_phase = 1
            self.boundary_safety_until = max(self.boundary_safety_until, now + (5 if guided else 25))
            self.avoid_cache_until = max(self.avoid_cache_until, self.boundary_safety_until)
            self.cache_best_distance = float("inf")
            self.roam_phase = 1
            self.roam_phase_since = now
        if (avoidance is not None and avoidance.boundary and self.boundary_phase == 4
                and heading is not None and not obstacle_stall):
            # A second edge at a corner can block a previously safe escape.
            self.boundary_phase = 0
        if avoidance and avoidance.boundary and self.obstacle_phase in (3, 5) and not obstacle_stall:
            self.obstacle_phase = 0
        if (guided and course and (escape or self.retreating) and not self.boundary_pending
                and not self.obstacle_pending and not obstacle_stall
                and (self.memory_avoidance or self.boundary_phase == 0)):
            # Replan each frame when injured. A multi-step remembered turn
            # can outlive the attack and trap us against the next pack.
            self.memory_avoidance = None
            self.boundary_phase = 0
            self.boundary_safety_until = float("-inf")
            self.obstacle_phase = 0
            self.cache_best_distance = float("inf")
            if avoidance:
                # The current heading is blocked. Rotate clear before W.
                turn = "D" if course.right > 0 else "A"
                return self._pulse(keyboard, turn, self._pivot_seconds(course), "critical_retreat_turn" if self.retreating
                                   else "attack_escape")
            # Allow one follow-up during a sharp turn, only along a recently
            # walked stretch and with a fresh rear check.
            if walked_forward and course.forward < 0 and not rear_blocked and not escape:
                self.retreat_reverse_until = now + 1.8
            return self._steer(keyboard, course,
                               "attack_escape" if escape else "critical_retreat_range",
                               (walked_forward or follow_reverse) and not rear_blocked)
        if (avoidance is not None and self.boundary_phase == 0 and self.obstacle_phase == 0
                and not self.boundary_pending and not self.obstacle_pending
                and not obstacle_stall):
            # A mapped collision is a no-go patch, even when a chest or boss
            # would otherwise pull the route back through it.
            self.memory_avoidance = avoidance
            self.boundary_target = avoidance.heading
            self.boundary_turn = avoidance.turn
            self.boundary_turn_steps = 0
            self.boundary_escape_steps = 2 if guided else (8 if avoidance.boundary else 5)
            self.boundary_phase = 2
            self.boundary_safety_until = max(self.boundary_safety_until, now + (3 if guided else 15))
            self.avoid_cache_until = max(self.avoid_cache_until, self.boundary_safety_until)
            self.cache_best_distance = float("inf")
            self.roam_phase_since = now
        if self.boundary_phase == 1:
            self.boundary_phase = 2
            return self._pulse(keyboard, "S", .8, "boundary_backtrack")
        if self.boundary_phase == 2:
            if self.boundary_target is None and heading is not None and self.boundary_turn_steps == 0:
                self.boundary_target = (-heading[0], -heading[1])
            if heading is not None and self.boundary_target is not None:
                hx, hy = heading
                tx, ty = self.boundary_target
                forward = hx * tx + hy * ty
                right = -tx * hy + ty * hx
                angle = math.atan2(right, forward)
                if abs(angle) > math.radians(20) and self.boundary_turn_steps < 5:
                    turn = (self.boundary_turn if abs(right) < .05 else
                            "D" if right > 0 else "A")
                    self.boundary_turn_steps += 1
                    return self._pulse(keyboard, turn,
                                       min(.55, max(.18, abs(angle) / math.radians(120))),
                                       self._escape_label("turn"))
            elif self.boundary_turn_steps < 3:
                # The arrow can disappear behind an effect or at low window
                # resolution. Use short turns rather than one blind long hold.
                self.boundary_turn_steps += 1
                return self._pulse(keyboard, self.boundary_turn, .45,
                                   self._escape_label("turn"))
            self.boundary_phase = 3
        if self.boundary_phase == 3:
            self.boundary_phase = 4
            self.walked_forward = True
            return self._moving_pulse(keyboard, None, .55, self._escape_label("inland"))
        if self.boundary_phase == 4:
            if self.boundary_escape_steps:
                self.boundary_escape_steps -= 1
                self.walked_forward = True
                return self._moving_pulse(keyboard, None, .55,
                                          self._escape_label("leave_corner"))
            self.boundary_phase = 0
            self.avoid_cache_until = max(self.avoid_cache_until, now + (1 if guided else 20))
            self.roam_phase_since = now
            if blocked_turn in ("A", "D"):
                # Check the learned edge before resuming a boss or cache
                # route in the same frame that boundary recovery ends.
                self.obstacle_pending = True
                self.obstacle_forced_turn = blocked_turn
        if self.obstacle_pending and self.obstacle_phase in (0, 3, 5):
            if wall_turn and not self.obstacle_forced_turn:
                self.obstacle_forced_turn = wall_turn
            blocked_again = (self.obstacle_phase in (3, 5)
                             or now - self.obstacle_last_at < 12)
            self.obstacle_pending = False
            self.obstacle_attempts += 1
            if self.obstacle_forced_turn is not None:
                self.obstacle_turn = self.obstacle_forced_turn
                self.obstacle_forced_turn = None
                self.obstacle_retries = 0
            elif blocked_again:
                self.obstacle_retries += 1
                if self.obstacle_retries >= 2:
                    self.obstacle_turn = "A" if self.obstacle_turn == "D" else "D"
                    self.obstacle_retries = 0
            else:
                self.obstacle_retries = 0
                self.obstacle_routes += 1
                if cache is not None and abs(cache.right) > 5:
                    self.obstacle_turn = "D" if cache.right > 0 else "A"
                else:
                    self.obstacle_turn = "D" if self.obstacle_routes % 2 else "A"
            # Start far enough to pass a tree or a small wall. Widen the
            # flank once for a rock face, then try the opposite side. Check
            # the terrain after every step rather than committing to a long
            # blind walk.
            # With live positions two checked strides are enough to pass
            # most pillars. A blind six-step flank can hit the next wall.
            self.obstacle_steps = ((2 + self.obstacle_retries) if guided
                                   else (6 + 2 * self.obstacle_retries))
            self.obstacle_phase = 2 if rear_blocked else 1
            self.obstacle_last_at = now
            self.avoid_cache_until = max(self.avoid_cache_until, now + 10)
            self.cache_best_distance = float("inf")
        if self.obstacle_phase == 1:
            self.obstacle_phase = 2
            return self._pulse(keyboard, "S", .8, "obstacle_backtrack")
        if self.obstacle_phase == 2:
            self.obstacle_phase = 3
            return self._pulse(keyboard, self.obstacle_turn, .55, "obstacle_turn")
        if self.obstacle_phase == 3:
            if self.obstacle_steps:
                self.obstacle_steps -= 1
                self.walked_forward = True
                return self._moving_pulse(keyboard, None, .45, "obstacle_detour")
            self.obstacle_phase = 4
        if self.obstacle_phase == 4:
            self.obstacle_phase = 5
            self.obstacle_steps = 2
            opposite = "A" if self.obstacle_turn == "D" else "D"
            # Keep most of the new heading: fully realigning aimed straight
            # back at the hill that blocked the original route.
            return self._pulse(keyboard, opposite, .12, "obstacle_realign")
        if self.obstacle_phase == 5:
            if self.obstacle_steps:
                self.obstacle_steps -= 1
                self.walked_forward = True
                return self._moving_pulse(keyboard, None, .45, "obstacle_probe")
            self.obstacle_phase = 0
            self.roam_phase_since = now
        if now < self.boundary_safety_until:
            # Keep going inland after the short edge maneuver. A nearby cache
            # or elite must not pull the player straight back to the border.
            self.walked_forward = True
            return self._moving_pulse(keyboard, None, .55, self._escape_label("safety"))
        if escape:
            self.cache_best_distance = float("inf")
            if course:
                return self._steer(keyboard, course, "attack_escape", walked_forward and not rear_blocked)
            self.walked_forward = True
            return self._moving_pulse(keyboard, orange.safer_turn(), .32, "attack_escape")
        if course and focus_enemy:
            self.foe_active = True
            self.cache_best_distance = float("inf")
            self.roam_phase_since = now
            return self._steer(keyboard, course,
                               "critical_retreat_range" if self.retreating else "foe_range",
                               walked_forward and not rear_blocked)
        if self.retreating:
            # Keep moving away from a close fight while passive healing has
            # time to work. Terrain and ground warnings above still take priority.
            self.foe_active = False
            self.foe_phase = 0
            self.cache_best_distance = float("inf")
            self.roam_phase_since = now
            if now - self.retreat_turn_at > 5:
                self.retreat_turn_at = now
                self.walked_forward = True
                return self._moving_pulse(keyboard, orange.safer_turn(), .55, "critical_retreat_turn")
            self.walked_forward = True
            return self._moving_pulse(keyboard, None, .55, "critical_retreat_move")
        if boss_due and not boss_visible:
            # The boss can leave the nameplate while another elite is nearby.
            # Sweep across the nearby terrain instead of circling a tree or
            # pole with the same turn direction on every search step.
            self.foe_active = True
            self.cache_best_distance = float("inf")
            self.roam_phase_since = now
            phase = self.boss_scan_phase
            self.boss_scan_phase = (phase + 1) % 8
            self.walked_forward = True
            if phase in (3, 7):
                return self._moving_pulse(keyboard, "D" if phase == 3 else "A",
                                          .35, "boss_search")
            return self._moving_pulse(keyboard, None, .55, "boss_search")
        self.boss_scan_phase = 0
        if focus_enemy:
            # Auto-cast spells favor elites and bosses. Orbit nearby instead
            # of running after loot or walking straight out of spell range.
            self.foe_active = True
            self.boss_scan_phase = 0
            self.cache_best_distance = float("inf")
            self.roam_phase_since = time.monotonic()
            phase = self.foe_phase
            self.foe_phase = (phase + 1) % 3
            self.walked_forward = True
            if phase == 0:
                return self._moving_pulse(keyboard, "D", .28, "foe_orbit")
            return self._moving_pulse(keyboard, None, .38, "foe_orbit")
        if self.foe_active:
            self.foe_active = False
            self.foe_phase = 0
            self.roam_phase_since = time.monotonic()
        if (now < self.pass_until and not outward and not avoidance
                and inland is None and not building.obstacle_turn):
            if cache is not None and cache.distance <= 14:
                # At 4-5 m a long flank can overshoot the chest entirely.
                # Reacquire it on this clear frame and use short cache steps.
                self.pass_until = float("-inf")
            else:
                self.walked_forward = True
                return self._moving_pulse(keyboard, None, .25, "obstacle_pass")
        if outward and course and (not cache or now <= self.avoid_cache_until):
            return self._steer(keyboard, course, "roam_inward", False)
        if cache is not None and time.monotonic() > self.avoid_cache_until:
            now = time.monotonic()
            if cache.distance < self.cache_best_distance - 1.5 or cache.distance > self.cache_best_distance + 18:
                if (math.isfinite(self.cache_best_distance)
                        and (cache.distance < self.cache_best_distance - 1.5
                             or cache.distance > self.cache_best_distance + 18)):
                    self.cache_detours = 0
                self.cache_best_distance = cache.distance
                self.cache_progress_at = now
            elif now - self.cache_progress_at > 6:
                self.cache_detours += 1
                self.cache_best_distance = float("inf")
                self.cache_progress_at = now
                self.roam_phase_since = now
                side = "A" if cache.right < 0 else "D"
                if cache.distance < 25 and self.cache_detours <= 2:
                    # Near a chest, orbit its marker and reacquire it instead
                    # of abandoning the only affordable cache on the map.
                    if self.cache_detours == 2:
                        side = "D" if side == "A" else "A"
                    self.walked_forward = True
                    return self._moving_pulse(keyboard, side, .45, "cache_detour")
                self.cache_detours = 0
                self.avoid_cache_until = now + (1 if guided else 12)
                return self._pulse(keyboard, side, .5, "cache_stuck")
            # Face the route before approaching a cache. Backing toward a
            # marker can cross an unseen doorway behind the camera.
            tolerance = .25 if cache.distance < 25 else .45
            angle = abs(math.atan2(cache.right, cache.forward))
            if cache.forward <= 0 or abs(cache.right) > max(2.5, cache.forward * tolerance):
                key = "D" if cache.right > 0 else "A"
                # Feralas logs show that longer turns often overshoot a nearby
                # icon and alternate A/D without reducing its distance.
                seconds = min(.34, max(.07, angle / math.radians(260)))
            else:
                key = "W"
                self.walked_forward = True
                seconds = .3 if cache.distance < 25 else (.45 if cache.distance < 40 else .65)
            self.last_cache_key = key
            if key == "W" and cache.distance >= 25:
                return self._moving_pulse(keyboard, None, seconds, "cache_seek")
            if (guided and health is not None and health >= RESUME_AT and not outward
                    and not avoidance and not building.obstacle_turn and inland is None
                    and cache.distance >= 10):
                # On a clear approach, cover ground while correcting a small
                # angle. Release W before the next read near the chest.
                if key != "W" and angle <= math.radians(42):
                    self.walked_forward = True
                    return self._pulse(keyboard, ("W", key), seconds, "cache_seek")
                if key == "W":
                    seconds = min(.55, cache.distance / 28)
            return self._pulse(keyboard, key, seconds, "cache_seek")
        if roam_turn:
            self.walked_forward = True
            self.roam_phase_since = now
            return self._moving_pulse(keyboard, roam_turn, .32, "roam_inward")
        if course:
            if (near_totems and guided and not outward and not avoidance
                    and inland is None and not building.obstacle_turn and not orange.risk):
                # Walking straight during OCR would take us past a 5 m
                # radius in one frame. Keep the curve on a clear patch;
                # the next capture checks for danger before reading text.
                self.totem_turn = previous_turn or ("A" if course.right < 0 else "D")
                self.walked_forward = True
                return self._moving_pulse(keyboard, self.totem_turn, .21, "totem_orbit")
            return self._steer(keyboard, course, "totem_spacing", False)
        if lair and lair.distance > 18 and now > self.avoid_cache_until:
            return self._steer(keyboard, lair, "lair_search", False)
        # Walk only where the camera has just checked the path. Turn once
        # between stretches so we never roam backwards into an unseen house.
        if time.monotonic() - self.roam_phase_since > 7:
            self.roam_phase = (self.roam_phase + 1) % 2
            self.roam_phase_since = time.monotonic()
            self.walked_forward = True
            return self._moving_pulse(keyboard, "D" if self.roam_phase else "A", .68, "move")
        self.walked_forward = True
        return self._moving_pulse(keyboard, None, .65, "move")
