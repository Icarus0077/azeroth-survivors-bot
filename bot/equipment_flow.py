"""Equip newly collected higher-tier Shaman gear after a completed run."""

from __future__ import annotations

from collections.abc import Callable
import json
import time

import mss
from PIL import Image

from bot.armory import GearCell, choose_upgrades, equipped_names, scan_grid
from bot.keyboard import GameKeyboard
from bot.mouse import click_client, move_client
from bot.vision import Observation, Vision
from bot.window import (activate_game_window, capture_client, enable_dpi_awareness,
                        find_game_window, game_is_foreground, restore_from_assistant_window)


def _read_until(hwnd: int, grabber: mss.MSS, vision: Vision, wanted: str | tuple[str, ...],
                seconds: float = 15,
                stop_requested: Callable[[], bool] | None = None) -> tuple[Image.Image, Observation]:
    deadline = time.monotonic() + seconds
    check_stop = stop_requested or GameKeyboard(hwnd).stop_requested
    last_state: str | None = None
    while time.monotonic() < deadline:
        if check_stop():
            raise RuntimeError("Stopped during equipment update")
        if not game_is_foreground(hwnd):
            restore_from_assistant_window(hwnd)
            time.sleep(.2)
            continue
        try:
            image = capture_client(hwnd, grabber)
        except RuntimeError:
            time.sleep(.2)
            continue
        observation = vision.observe(image)
        last_state = observation.state
        if observation.state == "occluded":
            restore_from_assistant_window(hwnd, occluded=True)
        elif observation.state == "pause_menu":
            _click_label(hwnd, image, observation, "BACK", (.4, .6), (.5, .7))
        elif observation.state in ((wanted,) if isinstance(wanted, str) else wanted):
            return image, observation
        time.sleep(.2)
    raise TimeoutError(f"Expected {wanted} screen after equipment navigation; last state: {last_state}")


def _click_label(hwnd: int, image: Image.Image, observation: Observation, label: str,
                 x_range: tuple[float, float], y_range: tuple[float, float]) -> bool:
    matches = [line for line in observation.lines if label in line.text.upper()
               and x_range[0] < line.x < x_range[1] and y_range[0] < line.y < y_range[1]]
    if not matches:
        return False
    line = max(matches, key=lambda item: item.confidence)
    return click_client(hwnd, round(image.width * line.x), round(image.height * line.y))


def _safe_grid(image: Image.Image, observation: Observation) -> tuple[tuple[GearCell, ...], dict[str, str]]:
    cells = scan_grid(image)
    names = equipped_names(observation.lines)
    slots = [cell.slot for cell in cells if cell.equipped]
    if observation.state != "armory" or len(slots) != 10 or len(set(slots)) != 10 or len(names) < 9:
        raise RuntimeError(f"Armory grid unclear: {len(slots)} badges, {len(set(slots))} slots, {len(names)} names")
    return cells, names


def _leave_result_screen(
        hwnd: int, image: Image.Image, observation: Observation,
        read_until: Callable[..., tuple[Image.Image, Observation]],
        log: Callable[..., None]) -> tuple[Image.Image, Observation]:
    result_state = observation.state
    for attempt in range(3):
        image, observation = read_until((result_state, "main_menu", "armory", "armory_character"))
        if observation.state != result_state:
            return image, observation
        if not _click_label(hwnd, image, observation, "MAIN MENU", (.5, .75), (.85, .98)):
            raise RuntimeError("Could not find Main Menu on the result screen")
        time.sleep(.55)
        image, observation = read_until((result_state, "main_menu", "armory", "armory_character"), seconds=5)
        if observation.state != result_state:
            return image, observation
        log("result_still_open", attempt=attempt + 1)
    raise RuntimeError("Main Menu did not open after three confirmed result clicks")


def equip_after_run(hwnd: int, grabber: mss.MSS, vision: Vision, end_image: Image.Image,
                    end_observation: Observation, log: Callable[..., None],
                    stop_requested: Callable[[], bool] | None = None) -> None:
    """Leave the result screen, improve gear, and stop at the main menu."""
    def read_until(wanted: str | tuple[str, ...], seconds: float = 15) -> tuple[Image.Image, Observation]:
        return _read_until(hwnd, grabber, vision, wanted, seconds, stop_requested)

    if end_observation.state in {"victory", "defeat"}:
        end_image, end_observation = _leave_result_screen(
            hwnd, end_image, end_observation, read_until, log)
    elif end_observation.state not in ("main_menu", "armory", "armory_character"):
        return
    image, observation = read_until(("main_menu", "armory", "armory_character"))
    # The menu can be visible before it accepts the first click after a run.
    # Only retry when a fresh frame still shows the menu and its Armory label.
    for attempt in range(3):
        if observation.state != "main_menu":
            break
        if not _click_label(hwnd, image, observation, "ARMORY", (.3, .6), (.5, .7)):
            raise RuntimeError("Could not find Armory on the main menu")
        time.sleep(.45)
        image, observation = read_until(("armory", "armory_character", "main_menu"))
        if observation.state != "main_menu":
            break
        log("armory_still_on_menu", attempt=attempt + 1)
    else:
        raise RuntimeError("Armory did not open after three confirmed menu clicks")
    if observation.state == "armory_character":
        if not _click_label(hwnd, image, observation, "COLLECTION", (.42, .55), (.18, .28)):
            raise RuntimeError("Could not open Armory Collection")
        image, observation = read_until("armory")
    def read_grid() -> tuple[Image.Image, Observation, tuple[GearCell, ...], dict[str, str]]:
        # A hover cursor can cover an equipped badge or open an item tooltip.
        if not move_client(hwnd, round(image.width * .86), round(image.height * .48)):
            raise RuntimeError("Armory lost focus")
        time.sleep(.25)
        grid_image, grid_observation = read_until("armory", seconds=5)
        cells, names = _safe_grid(grid_image, grid_observation)
        return grid_image, grid_observation, cells, names

    image, observation, cells, names = read_grid()
    for _ in range(10):
        upgrades = choose_upgrades(cells, names)
        if not upgrades:
            log("equipment_checked", slots=sum(cell.equipped for cell in cells), upgrades=0)
            break
        selected = upgrades[0]
        current = next((cell for cell in cells if cell.slot == selected.slot and cell.equipped), None)
        if not click_client(hwnd, selected.x, selected.y, button="right"):
            raise RuntimeError(f"Could not equip {selected.slot} {selected.rarity}")
        image, observation, cells, names = read_grid()
        if not any(cell.slot == selected.slot and cell.rarity == selected.rarity and cell.equipped for cell in cells):
            raise RuntimeError(f"Equipment change did not register: {selected.slot} {selected.rarity}")
        log("equip", slot=selected.slot, from_rarity=current.rarity if current else None,
            to_rarity=selected.rarity)
    if not _click_label(hwnd, image, observation, "DONE", (.9, 1), (.15, .3)):
        raise RuntimeError("Could not close Armory")
    read_until("main_menu")
    log("equipment_done")


def main() -> None:
    """Retry the equipment update from a result screen, the main menu or Armory."""
    enable_dpi_awareness()
    hwnd = find_game_window()
    if not activate_game_window(hwnd):
        raise SystemExit("Focus the Azeroth Survivors Brave window and try again")
    with mss.MSS() as grabber:
        vision = Vision()
        image = capture_client(hwnd, grabber)
        observation = vision.observe(image)
        if observation.state not in {"victory", "defeat", "main_menu", "armory", "armory_character"}:
            raise SystemExit(f"Expected a result screen, main menu or Armory, found {observation.state}")
        equip_after_run(hwnd, grabber, vision, image, observation,
                        lambda kind, **fields: print(json.dumps({"kind": kind, **fields}), flush=True))


if __name__ == "__main__":
    main()
