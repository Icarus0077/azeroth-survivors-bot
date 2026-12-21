"""Read-only screenshot proof for the current Brave game window."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import mss

from bot.window import capture_client, client_bounds, enable_dpi_awareness, find_game_window, game_is_foreground


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("artifacts/probe.png"))
    parser.add_argument("--wait-focus", type=float, default=0.0, help="Seconds to wait for the user to focus Brave")
    args = parser.parse_args()

    enable_dpi_awareness()
    hwnd = find_game_window()
    deadline = time.monotonic() + args.wait_focus
    while not game_is_foreground(hwnd) and time.monotonic() < deadline:
        time.sleep(0.1)
    if not game_is_foreground(hwnd):
        raise SystemExit("Activate the Azeroth Survivors Brave window before probing")
    bounds = client_bounds(hwnd)
    with mss.MSS() as grabber:
        image = capture_client(hwnd, grabber)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output)
    print(json.dumps({"hwnd": hwnd, "bounds": bounds.__dict__, "image": str(args.output.resolve()), "size": image.size}))


if __name__ == "__main__":
    main()
