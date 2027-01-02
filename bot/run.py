"""Play one already selected Azeroth Survivors run in the visible Brave window."""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
import json
import math
from pathlib import Path
import time

import mss

from bot.buildings import detect_building
from bot.boundary import BoundaryTracker, boundary_warning_count
from bot.bosses import BossRoute, ZONE_BOSSES
from bot.cdp import CdpSession, DEFAULT_PROFILE
from bot.keyboard import GameKeyboard, VK
from bot.equipment_flow import equip_after_run
from bot.focus import FoeFocus, GuidedFocus
from bot.game_clock import GameClock
from bot.hazards import (EscapeWindow, HealthWindow, RESUME_AT, RETREAT_BELOW,
                         detect_orange_hazard)
from bot.minimap import CacheBudget, bank_turn, find_lair, map_heading, map_texture, map_translation
from bot.memory import BotMemory, defeat_cause
from bot.mouse import click_client
from bot.movement import Movement
from bot.obstacles import ForwardProgress, NavigationMemory, ObstacleTracker, WaterStallTracker
from bot.reroll import Rerolls
from bot.terrain import detect_water
from bot.vision import (TOTEM_SPELLS, Vision, canonical_spell, choose_card, choose_treasure,
                        hud_health_fraction, movement_in_chat, preferred_jewelry,
                        spell_details)
from bot.window import (activate_game_window, capture_client, enable_dpi_awareness,
                        find_game_window, game_is_foreground, restore_from_assistant_window)
from bot.zoneguide import Guide, decode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-seconds", type=int, default=45 * 60, help="Wall-clock guard for one run")
    parser.add_argument("--wait-focus", type=int, default=60)
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts/runs"))
    parser.add_argument("--background", action="store_true", help="Control a dedicated Brave tab without Windows focus")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    args = parser.parse_args()
    enable_dpi_awareness()
    hwnd = CdpSession.connect(args.profile) if args.background else find_game_window()
    run_dir = args.artifacts / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "events.jsonl"

    def log(kind: str, **fields: object) -> None:
        record = {"at": datetime.now().isoformat(timespec="seconds"), "kind": kind, **fields}
        line = json.dumps(record, ensure_ascii=True)
        with log_path.open("a", encoding="utf-8") as file:
            file.write(line + "\n")
        print(line, flush=True)

    def record_turn_stall(timer: str | None) -> None:
        # A series of pivots does not prove a collision on the new heading.
        # Keep the evidence locally without adding a permanent terrain mark.
        progress.reset()
        image.save(run_dir / f"obstacle-{int(captured_at-start):04d}.png", compress_level=1)
        log("obstacle_stall", timer=timer, zone=boss_route.zone,
            displacement=round(blocked_step, 1), position=sample.position,
            heading=heading, previous_action=last_movement_result, reason="turns",
            wall_side=building.wall_side, scenery=building.scenery)

    vision = Vision()
    movement = Movement(hwnd)
    boundary_tracker = BoundaryTracker()
    obstacle_tracker = ObstacleTracker()
    progress = ForwardProgress()
    navigation = NavigationMemory()
    memory = BotMemory(args.artifacts.parent / "bot_memory.json")
    guide = Guide.from_memory(memory.data)
    water_stall_tracker = WaterStallTracker()
    foe_focus = FoeFocus()
    guided_focus = GuidedFocus()
    boss_route = BossRoute()
    game_clock = GameClock(max_seconds=min(args.max_seconds, 45 * 60))
    activate_game_window(hwnd)
    deadline = time.monotonic() + args.wait_focus
    while not game_is_foreground(hwnd) and time.monotonic() < deadline:
        if restore_from_assistant_window(hwnd):
            break
        time.sleep(0.1)
    if not game_is_foreground(hwnd):
        raise SystemExit("Focus the existing Azeroth Survivors Brave window and try again")
    start = time.monotonic()
    last_snapshot = start - 60
    last_state = None
    level_up_since = 0.0
    known_spells: set[str] = set()
    known_items: set[str] = set()
    pending_treasure = None
    declined_items: set[str] = set()
    rerolls = Rerolls()
    last_health: float | None = None
    health_window = HealthWindow()
    last_game_seconds = 0
    previous_terrain = None
    last_relocalize = float("-inf")
    last_movement_result: str | None = None
    fast_dodges = 0
    danger_frames = deque(maxlen=4)
    cache_budget = CacheBudget()
    cache_recorded = False
    last_cache_affordable: bool | None = None
    last_click = 0.0
    last_guide_status = None
    last_position = None
    flight = EscapeWindow()
    chat_cancelled = False
    outcome = "timeout"
    log("start", hwnd="background_brave" if isinstance(hwnd, CdpSession) else hwnd,
        directory=str(run_dir.resolve()))
    if memory.error:
        log("memory_error", error=memory.error)
    try:
        with mss.MSS() as grabber, GameKeyboard(hwnd) as keyboard:
            while time.monotonic() - start < args.max_seconds:
                if keyboard.stop_requested():
                    outcome = "stopped_f8"
                    break
                if not game_is_foreground(hwnd):
                    keyboard.release_all()
                    previous_terrain = None
                    memory.save_navigation(navigation, time.monotonic())
                    memory.unbind()
                    navigation.reset()
                    obstacle_tracker.stalled_frames = 0
                    water_stall_tracker.stalled_frames = 0
                    last_movement_result = None
                    # Let the user switch windows freely while the game is paused.
                    if last_state == "pause_menu":
                        time.sleep(0.2)
                        continue
                    if last_state != "focus_lost":
                        log("focus_lost")
                        last_state = "focus_lost"
                    if restore_from_assistant_window(hwnd):
                        log("focus_restored")
                        continue
                    time.sleep(0.2)
                    continue
                try:
                    image = capture_client(hwnd, grabber)
                except RuntimeError:
                    keyboard.release_all()
                    previous_terrain = None
                    memory.save_navigation(navigation, time.monotonic())
                    memory.unbind()
                    navigation.reset()
                    obstacle_tracker.stalled_frames = 0
                    water_stall_tracker.stalled_frames = 0
                    last_movement_result = None
                    if isinstance(hwnd, CdpSession):
                        raise
                    time.sleep(0.2)
                    continue
                captured_at = time.monotonic()
                previous = guide.last
                sample = guide.observe(decode(image), captured_at)
                if sample:
                    if sample.zone and boss_route.zone is None:
                        boss_route.zone = sample.zone
                        log("boss_route", event="zone", zone=sample.zone, boss=boss_route.current,
                            number=boss_route.target_number, source="ZoneGuide")
                    if previous is None or sample.totems != previous.totems:
                        log("totems", estimated=sample.totems, goal=guide.goal,
                            last_gap_m=sample.last_gap, spacing_goal_m=guide.spacing)
                    locked = guided_focus.lock
                    guide_events = boss_route.confirm_schedule(sample.bosses)
                    sample = guided_focus.observe(sample, boss_route)
                    if locked and locked is not guided_focus.lock:
                        if locked.kind == "guardian" and sample.kills == locked.kills:
                            log("foe_focus", event="disengaged", target=locked.kind, serial=locked.serial,
                                reason="boss_instead_of_distant_guardian", source="ZoneGuide")
                        else:
                            log("foe_focus", event="slain", target=locked.kind, serial=locked.serial,
                                confirmed_total=sample.kills, source="ZoneGuide")
                    guide_events += boss_route.guided_contact(sample.kind)
                    for event in guide_events:
                        log("boss_route", event=event.kind, zone=boss_route.zone,
                            boss=event.boss, number=event.number, source="ZoneGuide",
                            timer=(f"{last_game_seconds // 60:02d}:{last_game_seconds % 60:02d}"
                                   if last_game_seconds else None), clock_source="last_read")
                    if sample.kind and locked is not guided_focus.lock:
                        log("foe_focus", event="engaged", target=sample.kind, serial=sample.serial,
                            source="ZoneGuide")
                heading = map_heading(image)
                outward = bool(sample and heading and guide.outward(sample, heading))
                water = detect_water(image)
                orange = detect_orange_hazard(image)
                hit = False
                pressured = False
                contact = False
                fast_health = None
                # The first live frame after choosing a card is often the
                # only chance to get clear of melee. The dimmed menu has
                # neither a live ZoneGuide tick nor a readable health bar.
                after_choice = bool(last_state in ("level_up", "treasure", "amulet_swap")
                                    and last_click >= level_up_since and heading and sample
                                    and previous and sample.zone == previous.zone
                                    and sample.tick != previous.tick)
                if last_state == "playing" or after_choice:
                    fast_health = hud_health_fraction(image)
                    peak = health_window.observe(captured_at, fast_health)
                    hit = guide.quick_retreat(sample, peak, fast_health)
                    contact = bool(fast_health is not None and orange.melee_side)
                    pressured = flight.damage(captured_at, fast_health, hit)
                    if hit:
                        log("health_warning", health=fast_health, peak=peak,
                            target=sample.kind if sample else None, zone=boss_route.zone)
                    if fast_health is not None:
                        last_health = fast_health
                escaping = movement.river.active
                building = detect_building(image, in_river=water.surrounded or escaping)
                inland = None if building.inside else bank_turn(image)
                # Keep the last few seconds of a dangerous fight locally. PNG
                # encoding must not hold up the escape itself.
                if (sample and fast_health is not None and fast_health < RETREAT_BELOW
                        and (not danger_frames or captured_at - danger_frames[-1][0] >= .5)):
                    danger_frames.append((captured_at, image))
                # Walking and totem turns continue through OCR. Interrupt them
                # as soon as the current frame shows an unsafe path.
                incoming = fast_health is not None and guide.incoming(
                    sample, swarm=flight.surrounded(captured_at) or orange.group)
                if incoming:
                    log("approach_warning", zone=sample.zone, target=sample.kind, serial=sample.serial,
                        distance_m=round(math.hypot(*sample.target), 2),
                        closing_m=round(guide.closing_m, 2), health=fast_health, rush=guide.boss_rush)
                    if guide.boss_rush:
                        flight.close_enemy(captured_at)
                alert_lines = ()
                banner = None
                if fast_health and not chat_cancelled and fast_dodges < 3:
                    alert_lines = vision.alert_lines(image)
                    banner = flight.observe_alerts(captured_at, alert_lines, quick=True)
                fast_alert = banner is not None
                # Burst damage beside one visible mob can precede the
                # second readable name. Never reverse into that chase.
                runner_pressure = flight.runner_visible and (hit or contact)
                if runner_pressure or (contact and (orange.group or hit)):
                    flight.warning(captured_at, "swarm")
                swarm = flight.surrounded(captured_at)
                resume_escape = bool(after_choice and fast_health and
                                     (fast_health < RETREAT_BELOW or swarm or hit or contact
                                      or fast_alert or incoming or orange.risk))
                blocked_step = progress.update(
                    sample.position if sample else None, sample.tick if sample else None,
                    movement.walked_forward and (last_state == "playing" or resume_escape),
                    preview=last_movement_result in ("obstacle_preview", "obstacle_clearance"),
                    breakout=swarm)
                at_wall = bool(building.wall_side or building.obstacle_turn)
                danger = (orange.risk or hit or pressured or contact or incoming or fast_alert or resume_escape
                          or (swarm and orange.crowded_side is not None)
                          or (at_wall and flight.active(captured_at)))
                terrain_risk = (water.risk or water.surrounded or building.inside or building.turn_away
                                or building.obstacle_turn or outward or blocked_step is not None
                                or (sample and heading and guide.guard(sample, heading, navigation, captured_at)))
                unsafe = danger or terrain_risk
                near_totems = bool(not unsafe and inland is None and not flight.active(captured_at)
                                   and sample and heading and guide.can_circle(sample, captured_at, navigation))
                chest_in_view = sample and (sample.cache or sample.alternate)
                if movement.totem_turn and (not near_totems or
                                            (chest_in_view and cache_budget.affordable(captured_at))):
                    keyboard.release_all()
                    movement.totem_turn = None
                elif unsafe:
                    # The next full text read takes about a second. Keep an
                    # existing forward escape only when this frame also clears it.
                    maintain = (fast_dodges > 0 and not terrain_risk and inland is None
                                and movement.walked_forward and last_state == "playing"
                                and sample and heading and fast_health is not None
                                and not escaping and movement.shore_direction is None
                                and not movement.boundary_pending and not movement.boundary_phase
                                and not orange.melee_ahead and orange.ahead_red < .10)
                    onward = (guide.course(sample, heading, captured_at, escape=True, swarm=swarm,
                                           wall_side=building.wall_side,
                                           navigation=navigation, hazard=orange) if maintain else None)
                    if not onward or onward.forward < .9:
                        keyboard.release(VK["W"])
                # A wall can force a turn in place. Recheck the new heading
                # immediately instead of waiting for OCR with no movement key
                # held. Require fresh game ticks and a visible health bar for
                # follow-ups. A pack still landing hits can take most of the
                # health bar during one full read. Allow two extra steps
                # under pressure and two more for an immediate danger.
                fresh = (sample and previous and sample.tick != previous.tick and heading
                         and fast_health is not None)
                after_turn = last_movement_result in ("obstacle_preview", "obstacle_clearance",
                                                      "obstacle_reorient", "orange_blocked_turn") or (
                    not movement.walked_forward and last_movement_result in (
                        "attack_escape", "orange_inland", "orange_route", "critical_retreat_turn"))
                urgent = (fresh and (fast_health < RETREAT_BELOW or swarm or guide.boss_rush
                                     or (after_turn and flight.active(captured_at)))
                          and not movement.boundary_pending and not movement.boundary_phase)
                pinned = bool(blocked_step is not None and not movement.walked_forward
                              and urgent and swarm and fast_health > 0)
                skirt = not incoming and flight.can_skirt_totems(captured_at, fast_health)
                # Check the curve before walking through a full OCR pass
                # and overshooting the totems. Always recheck the terrain.
                follow_arc = (skirt and fresh and not terrain_risk and not at_wall and sample.kind
                              and sample.last_totem and sample.cooldown is not None
                              and 2 <= math.hypot(*sample.last_totem) <= 2.5 * guide.spacing)
                # A pillar can appear late in a breakout, even on a healing
                # tick. Pivot now and check the new lane before pausing for
                # text recognition. Cap the burst even if a ring persists.
                extend_escape = (3 <= fast_dodges < 7 and urgent and swarm and fast_health > 0 and (
                    orange.risk or (pressured and hit and fast_health <= .55)
                    or (fast_dodges < 5 and (pressured or incoming or at_wall))
                    or (fast_dodges < 6 and after_turn and not at_wall and not terrain_risk)))
                quick = ((fast_dodges == 0 and (danger or (fresh and building.scenery)))
                         or (fast_dodges < 2 and urgent and follow_arc)
                         or (fast_dodges < 3 and urgent and (danger or after_turn or pinned))
                         or extend_escape)
                if (quick and (last_state == "playing" or resume_escape) and fast_health
                        and not chat_cancelled
                        and (blocked_step is None or pinned)
                        and not (water.risk or water.surrounded or movement.river.active
                                 or movement.shore_direction is not None
                                 or building.inside or building.turn_away or inland is not None)):
                    fast_dodges += 1
                    quick_now = time.monotonic()
                    quick_timer = (f"{last_game_seconds // 60:02d}:{last_game_seconds % 60:02d}"
                                   if last_game_seconds else None)
                    guard = guide.guard(sample, heading, navigation, quick_now)
                    short_exit = bool(fresh and guide.short_exit(
                        sample, heading, quick_now, navigation, orange, pinned=pinned))
                    dodge = (guide.course(sample, heading, quick_now, escape=True, swarm=swarm,
                                          skirt_totems=skirt,
                                          wall_side=building.wall_side,
                                          navigation=navigation, hazard=orange)
                             if sample and heading else None)
                    if fast_alert:
                        log("escape_warning", reason=banner, fast=True, health=last_health,
                            zone=boss_route.zone, game_seconds=last_game_seconds)
                    if contact:
                        flight.close_enemy(quick_now)
                        log("melee_warning", side=orange.melee_side, group=orange.group, fast=True,
                            health=last_health, zone=boss_route.zone, game_seconds=last_game_seconds)
                    quick_result = movement.step(keyboard, False, water, None, building,
                                                 preview_stall=pinned, short_exit=short_exit,
                                                 orange=orange, health=last_health, heading=heading,
                                                 course=dodge, escape=incoming or flight.active(quick_now),
                                                 outward=outward,
                                                 avoidance=guard, guided=bool(sample),
                                                 rear_blocked=swarm or guide.rear_blocked(sample, heading, navigation, quick_now))
                    if pinned:
                        record_turn_stall(quick_timer)
                    last_movement_result = quick_result
                    log("obstacle_recovery" if quick_result.startswith("obstacle_") else
                        "orange_avoidance" if orange.risk else "critical_retreat",
                        action=quick_result, fast=True, after_choice=resume_escape,
                        step=fast_dodges, health=last_health,
                        swarm=swarm, runner=flight.runner_visible, crowded_side=orange.crowded_side,
                        turn=round(dodge.right, 2) if dodge else None,
                        wall_side=building.wall_side, obstacle_turn=movement.visual_turn,
                        scenery=building.scenery,
                        position=sample.position if sample else None,
                        last_totem_m=(round(math.hypot(*sample.last_totem), 2)
                                      if sample and sample.last_totem else None),
                        skirt_allowed=skirt,
                        distance_m=round(math.hypot(*sample.target), 2) if sample and sample.target else None,
                        timer=quick_timer,
                        zone=boss_route.zone, boss=boss_route.target if boss_route.seen else None,
                        ring=orange.ring, ahead_red=round(orange.ahead_red, 2),
                        left=round(orange.left, 2), near_left=round(orange.near_left, 2),
                        underfoot=round(orange.underfoot, 2), right=round(orange.right, 2),
                        near_right=round(orange.near_right, 2))
                    if quick_result == "stop":
                        outcome = "stopped_f8"
                        break
                    continue
                fast_dodges = 0
                observation = vision.observe(image)
                if observation.state == "playing" and movement_in_chat(observation.lines):
                    keyboard.release_all()
                    if not chat_cancelled:
                        keyboard.tap(VK["ESCAPE"])
                        log("chat_cancelled", timer=observation.timer)
                        chat_cancelled = True
                    previous_terrain = last_position = None
                    movement.walked_forward = False
                    obstacle_tracker.stalled_frames = 0
                    time.sleep(.15)
                    continue
                chat_cancelled = False
                if observation.state != "playing":
                    health_window.reset()
                    if observation.state not in ("level_up", "treasure", "amulet_swap"):
                        flight = EscapeWindow()
                    progress.reset()
                    last_position = None
                    previous_terrain = None
                    obstacle_tracker.stalled_frames = 0
                    water_stall_tracker.stalled_frames = 0
                    last_movement_result = None
                    movement.interrupt_cache_seek()
                now = time.monotonic()
                if observation.state == "playing" and bool(sample) != last_guide_status:
                    if last_guide_status is None:
                        print("ZoneGuide actief. De bot leest posities en schat de totemafstand." if sample else
                              "ZoneGuide niet gezien. Alleen beeldherkenning, zonder kistposities en totemtelling.",
                              flush=True)
                    last_guide_status = bool(sample)
                    log("zone_guide", active=bool(sample), zone=boss_route.zone,
                        combat_range_m=guide.combat_range(sample) if sample else None)
                if observation.health is not None:
                    if observation.state == "playing" and last_state != "playing":
                        health_window.observe(captured_at, observation.health)
                    last_health = observation.health
                # The replacement dialog can flicker between "treasure" and
                # "playing" without returning to the field. Count one cache
                # until the live clock or wallet is visible again.
                if observation.state == "playing" and (observation.timer is not None or (
                        observation.gold is not None and observation.cache_cost is not None)):
                    cache_recorded = False
                    pending_treasure = None
                    declined_items.clear()
                if observation.state == "playing" and observation.gold is not None and observation.cache_cost is not None:
                    cache_budget.observe(observation.gold, observation.cache_cost, now)
                    affordable = cache_budget.affordable(now)
                    if affordable != last_cache_affordable:
                        log("cache_budget", gold=observation.gold, cost=observation.cache_cost,
                            affordable=affordable)
                        last_cache_affordable = affordable
                game_clock.update(observation.timer, now)
                last_game_seconds = game_clock.seconds
                boss_events = boss_route.update(
                    lines=observation.lines, seconds=last_game_seconds,
                    bar_visible=observation.boss_active,
                    bar_name=observation.priority_name, guided=bool(sample or guided_focus.lock),
                    busy=foe_focus.active)
                locked = guided_focus.lock
                if (locked and locked.kind in ("boss", "finalBoss") and boss_route.seen
                        and observation.state == "playing" and (not sample or sample.kills > locked.kills)
                        and not boss_route.visible(observation.boss_active, observation.priority_name)
                        and boss_route.centre_defeat(observation.lines)):
                    # The HUD can disappear on a kill. Never wait forever
                    # for a missing counter or unlock on a chat line alone.
                    boss_events += boss_route.confirm_schedule(boss_route.target_number)
                    guided_focus.release()
                    log("foe_focus", event="slain", target=locked.kind, serial=locked.serial,
                        source="banner", timer=observation.timer)
                if observation.state == "victory" and boss_route.next_index == 4:
                    # The result overlay can replace the last death banner.
                    boss_events += boss_route.confirm_schedule(5)
                for event in boss_events:
                    log("boss_route", event=event.kind, zone=boss_route.zone,
                        boss=event.boss, number=event.number, timer=observation.timer)
                if observation.state == "occluded":
                    keyboard.release_all()
                    if last_state == "pause_menu":
                        time.sleep(0.2)
                        continue
                    if last_state != "occluded":
                        log("occluded")
                        last_state = "occluded"
                    restore_from_assistant_window(hwnd, occluded=True)
                    time.sleep(0.2)
                    continue
                state_frame = None
                rerolls.observe_state("treasure" if observation.swap else observation.state, now)
                if observation.state != last_state:
                    log("state", state=observation.state, timer=observation.timer, health=observation.health)
                    state_frame = f"state-{int(now-start):04d}-{observation.state}.png"
                    image.save(run_dir / state_frame)
                    last_state = observation.state
                    if observation.state in ("level_up", "treasure"):
                        level_up_since = now
                    if observation.state == "treasure" and not cache_recorded and any(
                            "BATTLEGROUND CACHE" in line.text.upper()
                            and .2 < line.x < .8 and .2 < line.y < .38
                            for line in observation.lines):
                        log("cache_opened", gold_before=cache_budget.gold, cost_before=cache_budget.cost,
                            timer=last_game_seconds)
                        cache_recorded = True
                    if observation.state == "treasure":
                        cache_budget.invalidate()
                        guide.pursued_cache = None
                if now - last_snapshot >= 30:
                    image.save(run_dir / f"frame-{int(now-start):04d}.png")
                    log("frame", elapsed=round(now-start, 1), timer=observation.timer,
                        health=observation.health, boss_active=observation.boss_active,
                        gold=observation.gold, cache_cost=observation.cache_cost)
                    last_snapshot = now
                if observation.state in ("victory", "defeat"):
                    keyboard.release_all()
                    outcome = observation.state
                    if outcome == "defeat":
                        cause = defeat_cause(observation.lines)
                        if cause:
                            log("defeat_cause", attack=cause[0], enemy=cause[1],
                                timer=observation.timer)
                        for at, frame in danger_frames:
                            if captured_at - at < 8:
                                frame.save(run_dir / f"danger-{int((at-start)*1000):07d}.png")
                    break
                if observation.state in ("menu", "main_menu", "armory", "armory_character", "left_run"):
                    keyboard.release_all()
                    outcome = observation.state
                    break
                if observation.state == "pause_menu":
                    keyboard.release_all()
                    time.sleep(0.2)
                    continue
                if observation.state == "amulet_swap":
                    keyboard.release_all()
                    swap = observation.swap
                    # Act only on the matching prompt immediately following
                    # our treasure click. Never send a generic Enter key.
                    if swap and pending_treasure and now - last_click <= 12:
                        button = swap.button(pending_treasure, observation.lines)
                        if button:
                            sent = click_client(hwnd, round(image.width * button.x),
                                                round(image.height * button.y))
                            accept = button == swap.confirm
                            log("amulet_swap", worn=swap.worn.name, new=swap.new.name,
                                accept=accept, click_sent=sent, game_seconds=last_game_seconds)
                            if sent:
                                if not accept:
                                    declined_items.add(pending_treasure.name.casefold())
                                known_items.difference_update(("amulet of the ancients", "the eye of hakkar"))
                                kept = preferred_jewelry(swap.new if accept else swap.worn)
                                if kept:
                                    known_items.add(kept)
                                pending_treasure = None
                                last_click = time.monotonic()
                    time.sleep(.2)
                    continue
                if observation.state in ("level_up", "treasure"):
                    keyboard.release_all()
                    movement.walked_forward = False
                    # Card art animates in after the title, and the chosen
                    # card can linger alone as the others fade after a click.
                    if not observation.cards or ((len(observation.cards) < 3 or
                                                  any(card.name == "UNKNOWN" for card in observation.cards))
                                                 and now - max(level_up_since, last_click) < 2.0):
                        time.sleep(0.25)
                        continue
                    if not rerolls.offer_ready(observation.cards, observation.lines, now):
                        time.sleep(0.25)
                        continue
                    if observation.state == "level_up":
                        pending_treasure = None
                        declined_items.clear()
                        known_spells.update(canonical_spell(card.name) for card in observation.cards
                                            if card.name != "UNKNOWN" and not card.is_new)
                    if now - last_click > 0.8:
                        options = tuple(c for c in observation.cards if c.name.casefold() not in declined_items)
                        if not options:
                            time.sleep(.25)
                            continue
                        card = (choose_card(observation.cards, last_health, known_spells,
                                            observation.lines, game_seconds=last_game_seconds,
                                            needs_totems=guide.needs_totems(
                                                last_game_seconds, ZONE_BOSSES[boss_route.zone][-1][0]*60
                                                if boss_route.zone else 16*60))
                                if observation.state == "level_up" else
                                choose_treasure(options, observation.lines, known_items))
                        button = rerolls.choose_button(observation.state, observation.cards,
                                                       card, observation.lines, known_items)
                        if button is not None:
                            frame = f"reroll-{int((now-start)*1000):07d}-{observation.state}.png"
                            image.save(run_dir / frame)
                            sent = click_client(hwnd, round(image.width * button.x),
                                                round(image.height * button.y))
                            log("reroll", screen=observation.state, remaining=rerolls.remaining,
                                selected_instead=card.name, click_sent=sent, offer_frame=frame)
                            if sent:
                                rerolls.clicked(observation.state, observation.cards,
                                                observation.lines, time.monotonic())
                                last_click = time.monotonic()
                            time.sleep(0.25)
                            continue
                        item = preferred_jewelry(card, observation.lines) if observation.state == "treasure" else None
                        choices = [dict(c.__dict__, **spell_details(c, observation.lines))
                                   for c in observation.cards]
                        # Reuse the state image only if it is this exact offer. The
                        # first frame may still be animating when the menu appears.
                        offer_frame = None
                        if observation.state == "level_up" and any(
                                canonical_spell(c.name) in TOTEM_SPELLS for c in observation.cards):
                            offer_frame = state_frame
                            if offer_frame is None:
                                offer_frame = f"totem-offer-{int((now-start)*1000):07d}.png"
                                image.save(run_dir / offer_frame)
                        sent = click_client(hwnd, round(image.width * card.x), round(image.height * card.y))
                        log("card", number=card.number, name=card.name, rarity=card.rarity,
                            screen=observation.state, item=item, game_seconds=last_game_seconds,
                            health_at_choice=last_health, **spell_details(card, observation.lines),
                            choices=choices, click_sent=sent, offer_frame=offer_frame)
                        if sent:
                            if observation.state == "level_up" and card.name != "UNKNOWN":
                                known_spells.add(canonical_spell(card.name))
                            elif observation.state == "treasure":
                                pending_treasure = card
                                if item is not None:
                                    known_items.add(item)
                            last_click = time.monotonic()
                    time.sleep(0.25)
                    continue
                if observation.state == "ready":
                    ready_terrain = map_texture(image)
                    if not memory.bound:
                        loaded = memory.bind(boss_route.zone, ready_terrain, navigation, now)
                        if loaded:
                            log("memory_loaded", **loaded)
                    previous_terrain = ready_terrain
                    keyboard.tap(VK["W"], 0.3)
                    movement.walked_forward = True
                    time.sleep(0.2)
                    continue
                # Combat effects can briefly hide both the clock and health bar.
                # Keep moving if another HUD label still confirms active play.
                hud_visible = any(line.y < .17 and (
                    "next boss in" in line.text.casefold()
                    or line.text.casefold().startswith("kills ")) for line in observation.lines)
                if observation.health == 0 or (
                        observation.timer is None and observation.health is None and not hud_visible):
                    keyboard.release_all()
                    movement.walked_forward = False
                    last_movement_result = None
                    time.sleep(.1)
                    continue

                # The fast HUD and the full read share one screenshot. Count
                # its health once, even if the second pass finishes much later.
                if fast_health is None:
                    flight.damage(now, observation.health, hit)
                reason = flight.observe_alerts(now, observation.lines + alert_lines) or banner
                if orange.group or (orange.melee_side and flight.runner_visible):
                    flight.warning(now, "swarm")
                swarm = flight.surrounded(now)
                if reason:
                    log("escape_warning", timer=observation.timer, zone=boss_route.zone,
                        health=last_health, reason=reason)
                if orange.melee_side:
                    flight.close_enemy(now)
                    log("melee_warning", side=orange.melee_side, group=orange.group, fast=False,
                        health=last_health, zone=boss_route.zone, game_seconds=last_game_seconds)
                escape = incoming or flight.active(now)
                cache = None
                if sample and heading and not escape and not boss_route.due:
                    cache = guide.chest(sample, heading, now, cache_budget, last_health, navigation)
                boss_visible = boss_route.visible(observation.boss_active, observation.priority_name)
                if sample or guided_focus.lock:
                    focus_enemy = bool(guided_focus.lock)
                    searching = focus_enemy and (not sample or sample.target is None)
                    # A timer alone is enough to suspend loot. Keep moving
                    # by the totems while waiting for the actual spawn.
                    boss_due = boss_route.due and not focus_enemy and (
                        boss_visible or boss_route.seen or not near_totems)
                    if boss_due and boss_visible:
                        focus_enemy = True
                else:
                    previous_foe = foe_focus.name
                    focus_event = foe_focus.update(
                        visible=observation.boss_active and not boss_visible,
                        name=observation.priority_name,
                        messages=(line.text for line in observation.lines
                                  if (line.x < .6 and line.y > .7) or .2 < line.y < .6),
                        now=now, allow_new=not boss_route.due)
                    if focus_event:
                        log("foe_focus", event=focus_event, target=foe_focus.name or previous_foe,
                            timer=observation.timer)
                    boss_due = boss_route.due and not foe_focus.active
                    focus_enemy = foe_focus.active or (boss_due and boss_visible)
                    searching = foe_focus.searching
                terrain = map_texture(image)
                if not memory.bound:
                    loaded = memory.bind(boss_route.zone, terrain, navigation, now)
                    if loaded:
                        log("memory_loaded", **loaded)
                        previous_terrain = terrain
                translation = map_translation(previous_terrain, terrain)
                displacement = None if translation is None else math.hypot(*translation)
                if sample and last_position is not None:
                    displacement = math.dist(sample.position, last_position)
                last_position = sample.position if sample else None
                previous_terrain = terrain
                navigation.observe(translation)
                if (navigation.missed_translations >= 2 and terrain is not None
                        and memory.bound and now - last_relocalize >= 8):
                    # The old coordinate frame is no longer trustworthy.
                    # Match the current minimap to a known area, or start a
                    # new local area while retaining the earlier one on disk.
                    memory.unbind()
                    loaded = memory.bind(boss_route.zone, terrain, navigation, now)
                    if loaded:
                        log("memory_relocalized", **loaded)
                        previous_terrain = terrain
                        last_relocalize = now
                boundary = boundary_tracker.update(observation.lines, displacement,
                                                   movement.walked_forward,
                                                   escaping=(movement.boundary_phase == 4
                                                             and not (orange.risk or movement.orange_escaping
                                                                      or water.risk or water.surrounded
                                                                      or building.inside or building.turn_away)))
                boundary_count = boundary_warning_count(observation.lines)
                if boundary:
                    log("boundary_warning", timer=observation.timer, zone=boss_route.zone,
                        count=boundary_count,
                        displacement=None if displacement is None else round(displacement, 1))
                    saved = navigation.remember(heading, movement.boundary_turn, now, boundary=True)
                    if sample:
                        guide.terrain.remember(heading, movement.boundary_turn, now, boundary=True)
                    persisted = memory.save_navigation(navigation, now) if saved else False
                    log("navigation_mark", timer=observation.timer, terrain="boundary",
                        saved=saved, persisted=persisted,
                        x=round(navigation.x, 1), y=round(navigation.y, 1))
                safe_ground = not (boundary or movement.boundary_phase in (1, 2, 3)
                                   or water.risk or water.surrounded or movement.river.active
                                   or movement.shore_direction is not None
                                   or building.inside or building.turn_away or inland is not None)
                obstacle_stall = obstacle_tracker.update(
                    displacement, movement.walked_forward, safe_ground=safe_ground,
                    recovering=movement.obstacle_phase in (3, 5))
                preview_stall = safe_ground and blocked_step is not None and not movement.walked_forward
                short_exit = bool(safe_ground and sample and heading and previous and sample.tick != previous.tick
                                  and guide.short_exit(sample, heading, now, navigation, orange, pinned=preview_stall))
                if preview_stall:
                    record_turn_stall(observation.timer)
                elif safe_ground and blocked_step is not None:
                    obstacle_stall = True
                    displacement = blocked_step
                water_stall = water_stall_tracker.update(
                    displacement, last_movement_result,
                    near_water=(water.risk or (inland is not None and abs(inland) > 35))
                    and not (water.surrounded or movement.river.active or orange.risk
                             or building.inside or building.turn_away))
                repeated_stall = False
                if obstacle_stall:
                    progress.reset()
                    if sample:
                        repeated_stall = guide.repeated_stall(sample, now)
                    image.save(run_dir / f"obstacle-{int(now-start):04d}.png")
                    log("obstacle_stall", timer=observation.timer, zone=boss_route.zone,
                        displacement=round(displacement, 1), position=sample.position if sample else None,
                        heading=heading, previous_action=last_movement_result, repeated=repeated_stall,
                        scenery=building.scenery)
                    # A red attack can take priority over the ordinary
                    # obstacle detour. The collision still belongs in memory.
                    obstacle_turn = orange.safer_turn() if orange.risk else movement.obstacle_turn
                    saved = navigation.remember(heading, obstacle_turn, now)
                    if sample:
                        guide.terrain.remember(heading, obstacle_turn, now)
                    persisted = memory.save_navigation(navigation, now) if saved else False
                    log("navigation_mark", timer=observation.timer, terrain="obstacle",
                        saved=saved, persisted=persisted,
                        x=round(navigation.x, 1), y=round(navigation.y, 1))
                if water_stall:
                    log("bank_stall", timer=observation.timer, zone=boss_route.zone,
                        displacement=round(displacement, 1))
                avoidance = guide.guard(sample, heading, navigation, now)
                course = None
                roam_turn = None
                skirt = not incoming and flight.can_skirt_totems(captured_at, observation.health)
                if sample and heading:
                    roam_turn = guide.roam_turn(sample, heading)
                    retreat = (last_health is not None and last_health < RETREAT_BELOW) or (
                        movement.retreating and (last_health is None or last_health < RESUME_AT))
                    course = guide.course(sample, heading, now, retreat, escape=escape,
                                          navigation=navigation, hazard=orange, swarm=swarm,
                                          skirt_totems=skirt,
                                          wall_side=building.wall_side,
                                          regroup=not incoming and flight.can_regroup(now, observation.health))
                lair = None
                if not guide.last and not focus_enemy and not boss_due and not movement.retreating:
                    # Without ZoneGuide the red flag can guide exploration,
                    # but must never trigger the cache wallet/collection path.
                    lair = find_lair(image)
                blocked_turn = (navigation.turn_away(heading, now)
                                if avoidance is None and not sample and not guide.recent(now) else None)
                # The Gold >= cache rule is identical in every zone. Terrain,
                # danger and boss branches still decide when pursuit is safe.
                was_inside = movement.inside
                movement_result = movement.step(keyboard, boundary, water, cache, building, inland, terrain,
                                                focus_enemy=focus_enemy,
                                                boss_due=boss_due or searching,
                                                boss_visible=boss_visible and not searching,
                                                course=course, lair=lair, guided=bool(sample), escape=escape,
                                                roam_turn=roam_turn, outward=outward,
                                                rear_blocked=swarm or guide.rear_blocked(sample, heading, navigation, now),
                                                orange=orange,
                                                health=last_health,
                                                obstacle_stall=obstacle_stall,
                                                preview_stall=preview_stall, short_exit=short_exit,
                                                repeated_stall=repeated_stall,
                                                near_totems=near_totems,
                                                water_stall=water_stall,
                                                blocked_turn=blocked_turn,
                                                heading=heading,
                                                avoidance=avoidance)
                last_movement_result = movement_result
                if movement_result == "stop":
                    outcome = "stopped_f8"
                    break
                if was_inside and not building.inside:
                    log("building_left", timer=observation.timer)
                if movement.river.active:
                    log("river_escape", timer=observation.timer, action=movement_result,
                        turn=None if inland is None else round(inland),
                        map_distance=movement.river.distance, detour=movement.river.detour,
                        dry_frames=movement.river.dry_frames)
                elif escaping and not building.inside:
                    log("river_exit", timer=observation.timer)
                if movement_result.startswith("building_"):
                    log(movement_result, timer=observation.timer, inside=building.inside,
                        turn=building.turn_away,
                        exit_x=None if building.exit_x is None else round(building.exit_x, 2))
                    if movement_result == "building_avoidance" or (building.inside and not was_inside):
                        image.save(run_dir / f"building-{int(now-start):04d}.png")
                if movement_result.startswith("boundary_"):
                    log("boundary_recovery", action=movement_result, timer=observation.timer,
                        health=observation.health, zone=boss_route.zone,
                        attempt=movement.boundary_attempts)
                if movement_result.startswith("memory_avoid_"):
                    log("memory_avoidance", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone,
                        terrain="boundary" if movement.memory_avoidance and movement.memory_avoidance.boundary
                        else "obstacle")
                if movement_result.startswith("obstacle_"):
                    log("obstacle_recovery", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone, attempt=movement.obstacle_attempts,
                        wall_side=building.wall_side, obstacle_turn=movement.visual_turn, scenery=building.scenery,
                        swarm=swarm, position=sample.position if sample else None,
                        remembered=bool(blocked_turn and not obstacle_stall))
                if movement_result == "bank_retrace":
                    log("bank_retrace", timer=observation.timer, zone=boss_route.zone,
                        displacement=None if displacement is None else round(displacement, 1))
                if movement_result == "boss_search":
                    if searching:
                        log("foe_search", timer=observation.timer,
                            target=guided_focus.lock.kind if guided_focus.lock else foe_focus.name)
                    else:
                        log("boss_search", timer=observation.timer, boss=boss_route.target,
                            number=boss_route.target_number, seen=boss_route.seen)
                if sample and movement_result in ("foe_range", "critical_retreat_range", "totem_spacing", "totem_orbit",
                                                  "roam_inward", "attack_escape", "orange_route"):
                    log("steering", action=movement_result, target=sample.kind, serial=sample.serial,
                        skirt_allowed=skirt,
                        swarm=swarm, runner=flight.runner_visible, crowded_side=orange.crowded_side,
                        wall_side=building.wall_side, turn=round(course.right, 2) if course else None,
                        distance_m=round(math.hypot(*sample.target), 2) if sample.target else None,
                        position=sample.position, outward=outward,
                        last_totem_m=round(math.hypot(*sample.last_totem), 2) if sample.last_totem else None,
                        cooldown=sample.cooldown, health=last_health)
                if movement_result in ("water_avoidance", "water_retrace", "shore_climb"):
                    log(movement_result, timer=observation.timer, health=observation.health,
                        surrounded=water.surrounded,
                        left=round(water.left, 2), ahead=round(water.ahead, 2),
                        right=round(water.right, 2), underfoot=round(water.underfoot, 2))
                if movement_result.startswith("orange_"):
                    log("orange_avoidance", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone, boss=boss_route.target if boss_route.seen else None,
                        ring=orange.ring,
                        ahead_red=round(orange.ahead_red, 2),
                        left=round(orange.left, 2), near_left=round(orange.near_left, 2),
                        underfoot=round(orange.underfoot, 2), right=round(orange.right, 2),
                        near_right=round(orange.near_right, 2))
                if movement_result.startswith("critical_retreat"):
                    log("critical_retreat", action=movement_result, timer=observation.timer,
                        health=last_health)
                if movement_result == "shore_escape":
                    log("shore_escape", timer=observation.timer, ahead=round(water.ahead, 2),
                        underfoot=round(water.underfoot, 2))
                if movement_result == "bank_turn" and inland is not None:
                    log("bank_turn", timer=observation.timer, degrees=round(inland))
                if movement_result == "cache_seek" and cache is not None:
                    log("cache_seek", key=movement.last_cache_key, distance=round(cache.distance, 1),
                        forward=round(cache.forward, 1), right=round(cache.right, 1),
                        gold=cache_budget.gold, cost=cache_budget.cost)
                if movement_result in ("cache_stuck", "cache_detour") and cache is not None:
                    if movement_result == "cache_stuck" and sample:
                        guide.blocked_chest(sample, now, cache, heading)
                    log(movement_result, distance=round(cache.distance, 1),
                        forward=round(cache.forward, 1), right=round(cache.right, 1),
                        gold=cache_budget.gold, cost=cache_budget.cost)
            if outcome in ("victory", "defeat"):
                try:
                    equip_after_run(hwnd, grabber, vision, image, observation, log,
                                    stop_requested=keyboard.stop_requested)
                except Exception as exc:
                    log("equipment_error", error=repr(exc))
    except Exception as exc:
        outcome = "error"
        log("error", error=repr(exc))
        raise
    finally:
        log("end", outcome=outcome, elapsed=round(time.monotonic()-start, 1))
        memory.save_navigation(navigation, time.monotonic())
        try:
            report = memory.record_run(log_path)
            log("memory_report", zone=report["zone"], issues=report["issues"],
                file=str(run_dir / "summary.json"))
            if report["issues"]:
                print("Botanalyse: " + " ".join(report["issues"]), flush=True)
            if memory.error:
                log("memory_error", error=memory.error)
        except (OSError, ValueError) as exc:
            log("memory_error", error=str(exc))
        if isinstance(hwnd, CdpSession):
            hwnd.close()


if __name__ == "__main__":
    main()
