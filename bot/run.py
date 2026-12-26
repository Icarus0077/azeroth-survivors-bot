"""Play one already selected Azeroth Survivors run in the visible Brave window."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import time

import mss

from bot.buildings import detect_building
from bot.boundary import BoundaryTracker, boundary_warning_count
from bot.bosses import BossRoute
from bot.cdp import CdpSession, DEFAULT_PROFILE
from bot.keyboard import GameKeyboard, VK
from bot.equipment_flow import equip_after_run
from bot.focus import FoeFocus
from bot.game_clock import GameClock
from bot.hazards import detect_orange_hazard
from bot.minimap import CacheBudget, bank_turn, find_cache, map_heading, map_texture, map_translation
from bot.memory import BotMemory, defeat_cause
from bot.mouse import click_client
from bot.movement import Movement
from bot.obstacles import NavigationMemory, ObstacleTracker, WaterStallTracker
from bot.terrain import detect_water
from bot.vision import (Vision, canonical_spell, choose_card, choose_treasure,
                        hud_health_fraction, preferred_jewelry)
from bot.window import (activate_game_window, capture_client, enable_dpi_awareness,
                        find_game_window, game_is_foreground, restore_from_assistant_window)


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

    vision = Vision()
    movement = Movement(hwnd)
    boundary_tracker = BoundaryTracker()
    obstacle_tracker = ObstacleTracker()
    navigation = NavigationMemory()
    memory = BotMemory(args.artifacts.parent / "bot_memory.json")
    water_stall_tracker = WaterStallTracker()
    foe_focus = FoeFocus()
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
    last_health: float | None = None
    last_game_seconds = 0
    previous_terrain = None
    last_relocalize = float("-inf")
    last_movement_result: str | None = None
    fast_dodge_armed = True
    cache_budget = CacheBudget()
    last_cache_affordable: bool | None = None
    last_click = 0.0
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
                water = detect_water(image)
                orange = detect_orange_hazard(image)
                if last_state == "playing":
                    fast_health = hud_health_fraction(image)
                    if fast_health is not None:
                        last_health = fast_health
                escaping = movement.river.active
                building = detect_building(image, in_river=water.surrounded or escaping)
                # Boss movement continues through OCR. Stop moving forward as soon
                # as the current frame shows an unsafe path.
                if orange.risk or water.risk or water.surrounded or building.inside or building.turn_away:
                    keyboard.release(VK["W"])
                # Boss ground warnings can resolve while OCR is still reading
                # the screen. Dodge one frame immediately, then require a full
                # observation before another fast dodge so menus stay readable.
                if (fast_dodge_armed and last_state == "playing" and orange.risk
                        and not (water.risk or water.surrounded or movement.river.active
                                 or movement.shore_direction is not None
                                 or building.inside or building.turn_away)):
                    fast_dodge_armed = False
                    quick_result = movement.step(keyboard, False, water, None, building,
                                                 orange=orange, health=last_health)
                    last_movement_result = quick_result
                    log("orange_avoidance", action=quick_result, fast=True,
                        timer=None if not last_game_seconds else
                        f"{last_game_seconds // 60:02d}:{last_game_seconds % 60:02d}",
                        zone=boss_route.zone, boss=boss_route.target if boss_route.due else None,
                        ring=orange.ring, ahead_red=round(orange.ahead_red, 2),
                        left=round(orange.left, 2), near_left=round(orange.near_left, 2),
                        underfoot=round(orange.underfoot, 2), right=round(orange.right, 2),
                        near_right=round(orange.near_right, 2))
                    if quick_result == "stop":
                        outcome = "stopped_f8"
                        break
                    continue
                fast_dodge_armed = True
                observation = vision.observe(image)
                if observation.state != "playing":
                    previous_terrain = None
                    obstacle_tracker.stalled_frames = 0
                    water_stall_tracker.stalled_frames = 0
                    last_movement_result = None
                    movement.interrupt_cache_seek()
                now = time.monotonic()
                if observation.health is not None:
                    last_health = observation.health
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
                    bar_name=observation.priority_name)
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
                if observation.state != last_state:
                    log("state", state=observation.state, timer=observation.timer, health=observation.health)
                    image.save(run_dir / f"state-{int(now-start):04d}-{observation.state}.png")
                    last_state = observation.state
                    if observation.state in ("level_up", "treasure"):
                        level_up_since = now
                    if observation.state == "treasure" and any(
                            "BATTLEGROUND CACHE" in line.text.upper()
                            and .2 < line.x < .8 and .2 < line.y < .38
                            for line in observation.lines):
                        log("cache_opened", gold_before=cache_budget.gold, cost_before=cache_budget.cost,
                            timer=last_game_seconds)
                    if observation.state == "treasure":
                        cache_budget.invalidate()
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
                    break
                if observation.state in ("menu", "main_menu", "armory", "armory_character", "left_run"):
                    keyboard.release_all()
                    outcome = observation.state
                    break
                if observation.state == "pause_menu":
                    keyboard.release_all()
                    time.sleep(0.2)
                    continue
                if observation.state in ("level_up", "treasure"):
                    keyboard.release_all()
                    # Card art and rarity labels animate in after the title.
                    if not observation.cards or ((len(observation.cards) < 3 or
                                                  any(card.name == "UNKNOWN" for card in observation.cards))
                                                 and now - level_up_since < 2.0):
                        time.sleep(0.25)
                        continue
                    if observation.state == "level_up":
                        known_spells.update(canonical_spell(card.name) for card in observation.cards
                                            if card.name != "UNKNOWN" and not card.is_new)
                    if now - last_click > 0.8:
                        card = (choose_card(observation.cards, last_health, known_spells,
                                            observation.lines, game_seconds=last_game_seconds)
                                if observation.state == "level_up" else
                                choose_treasure(observation.cards, observation.lines, known_items))
                        item = preferred_jewelry(card, observation.lines) if observation.state == "treasure" else None
                        log("card", number=card.number, name=card.name, rarity=card.rarity,
                            screen=observation.state, item=item, game_seconds=last_game_seconds,
                            choices=[c.__dict__ for c in observation.cards])
                        if click_client(hwnd, round(image.width * card.x), round(image.height * card.y)):
                            if observation.state == "level_up" and card.name != "UNKNOWN":
                                known_spells.add(canonical_spell(card.name))
                            elif item is not None:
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
                if observation.timer is None and observation.health is None and not hud_visible:
                    keyboard.release_all()
                    last_movement_result = None
                    time.sleep(.1)
                    continue

                # Resolve an affordable chest before starting a new elite
                # fight. A target already engaged remains locked until slain
                # or lost, and a due boss still takes precedence.
                cache = (find_cache(image) if cache_budget.affordable(now)
                         and (last_health is None or last_health >= .4) else None)
                prefer_cache = (cache is not None and now > movement.avoid_cache_until
                                and not boss_route.due)
                previous_foe = foe_focus.name
                focus_event = foe_focus.update(
                    visible=observation.boss_active, name=observation.priority_name,
                    messages=(line.text for line in observation.lines if line.x < .6 and line.y > .7),
                    now=now, allow_new=not prefer_cache)
                if focus_event:
                    log("foe_focus", event=focus_event, target=foe_focus.name or previous_foe,
                        timer=observation.timer)
                terrain = map_texture(image)
                if not memory.bound:
                    loaded = memory.bind(boss_route.zone, terrain, navigation, now)
                    if loaded:
                        log("memory_loaded", **loaded)
                        previous_terrain = terrain
                translation = map_translation(previous_terrain, terrain)
                displacement = None if translation is None else math.hypot(*translation)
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
                heading = map_heading(image)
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
                inland = None if building.inside else bank_turn(image)
                obstacle_stall = obstacle_tracker.update(
                    displacement, movement.walked_forward,
                    safe_ground=not (boundary or movement.boundary_phase in (1, 2, 3)
                                     or water.risk or water.surrounded or movement.river.active
                                     or movement.shore_direction is not None
                                     or building.inside or building.turn_away or inland is not None),
                    recovering=movement.obstacle_phase in (3, 5))
                water_stall = water_stall_tracker.update(
                    displacement, last_movement_result,
                    near_water=(water.risk or (inland is not None and abs(inland) > 35))
                    and not (water.surrounded or movement.river.active or orange.risk
                             or building.inside or building.turn_away))
                if obstacle_stall:
                    log("obstacle_stall", timer=observation.timer, zone=boss_route.zone,
                        displacement=round(displacement, 1))
                    # A red attack can take priority over the ordinary
                    # obstacle detour. The collision still belongs in memory.
                    obstacle_turn = orange.safer_turn() if orange.risk else movement.obstacle_turn
                    saved = navigation.remember(heading, obstacle_turn, now)
                    persisted = memory.save_navigation(navigation, now) if saved else False
                    log("navigation_mark", timer=observation.timer, terrain="obstacle",
                        saved=saved, persisted=persisted,
                        x=round(navigation.x, 1), y=round(navigation.y, 1))
                if water_stall:
                    log("bank_stall", timer=observation.timer, zone=boss_route.zone,
                        displacement=round(displacement, 1))
                avoidance = navigation.avoid(heading, now)
                blocked_turn = (navigation.turn_away(heading, now)
                                if avoidance is None else None)
                # The Gold >= cache rule is identical in every zone. Terrain,
                # danger and boss branches still decide when pursuit is safe.
                was_inside = movement.inside
                movement_result = movement.step(keyboard, boundary, water, cache, building, inland, terrain,
                                                focus_enemy=(foe_focus.active and not boss_route.due)
                                                or boss_route.visible(observation.boss_active, observation.priority_name),
                                                boss_due=boss_route.due,
                                                boss_visible=boss_route.visible(observation.boss_active, observation.priority_name),
                                                orange=orange,
                                                health=last_health,
                                                obstacle_stall=obstacle_stall,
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
                    if movement_result == "boundary_backtrack":
                        saved = navigation.remember(heading, movement.boundary_turn, now,
                                                    boundary=True)
                        persisted = memory.save_navigation(navigation, now) if saved else False
                        log("navigation_mark", timer=observation.timer, terrain="boundary",
                            saved=saved, persisted=persisted,
                            x=round(navigation.x, 1), y=round(navigation.y, 1))
                if movement_result.startswith("memory_avoid_"):
                    log("memory_avoidance", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone,
                        terrain="boundary" if movement.memory_avoidance and movement.memory_avoidance.boundary
                        else "obstacle")
                if movement_result.startswith("obstacle_"):
                    log("obstacle_recovery", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone, attempt=movement.obstacle_attempts,
                        remembered=bool(blocked_turn and not obstacle_stall))
                    if movement_result == "obstacle_backtrack":
                        saved = navigation.remember(heading, movement.obstacle_turn, now)
                        persisted = memory.save_navigation(navigation, now) if saved else False
                        log("navigation_mark", timer=observation.timer, terrain="obstacle",
                            saved=saved, persisted=persisted,
                            x=round(navigation.x, 1), y=round(navigation.y, 1))
                if movement_result == "bank_retrace":
                    log("bank_retrace", timer=observation.timer, zone=boss_route.zone,
                        displacement=None if displacement is None else round(displacement, 1))
                if movement_result == "boss_search":
                    log("boss_search", timer=observation.timer, boss=boss_route.target,
                        number=boss_route.target_number, seen=boss_route.seen)
                if movement_result in ("water_avoidance", "water_retrace", "shore_climb"):
                    log(movement_result, timer=observation.timer, health=observation.health,
                        surrounded=water.surrounded,
                        left=round(water.left, 2), ahead=round(water.ahead, 2),
                        right=round(water.right, 2), underfoot=round(water.underfoot, 2))
                if movement_result.startswith("orange_"):
                    log("orange_avoidance", action=movement_result, timer=observation.timer,
                        zone=boss_route.zone, boss=boss_route.target if boss_route.due else None,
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
