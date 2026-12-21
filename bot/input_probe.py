"""One short, focus guarded movement test inside an already started run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import mss
import numpy as np
import win32api
import win32con

from bot.keyboard import GameKeyboard, VK
from bot.window import capture_client, enable_dpi_awareness, find_game_window, game_is_foreground


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait-focus", type=float, default=30.0)
    parser.add_argument("--output", type=Path, default=Path("artifacts/input-probe"))
    parser.add_argument("--key", choices=sorted(VK), default="W")
    parser.add_argument("--seconds", type=float, default=0.5)
    parser.add_argument("--method", choices=("sendinput", "keybd_event"), default="sendinput")
    args = parser.parse_args()
    enable_dpi_awareness()
    hwnd = find_game_window()
    deadline = time.monotonic() + args.wait_focus
    while not game_is_foreground(hwnd) and time.monotonic() < deadline:
        time.sleep(0.05)
    if not game_is_foreground(hwnd):
        raise SystemExit("Game window was not focused in time")
    args.output.mkdir(parents=True, exist_ok=True)
    with mss.MSS() as grabber, GameKeyboard(hwnd) as keyboard:
        before = capture_client(hwnd, grabber)
        before.save(args.output / "before.png")
        if args.method == "sendinput":
            keyboard.hold(VK[args.key])
            try:
                time.sleep(args.seconds)
            finally:
                keyboard.release_all()
        else:
            win32api.keybd_event(VK[args.key], 0, 0, 0)
            try:
                time.sleep(args.seconds)
            finally:
                win32api.keybd_event(VK[args.key], 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.2)
        after = capture_client(hwnd, grabber)
        after.save(args.output / "after.png")
    a = np.asarray(before, dtype=np.int16)
    b = np.asarray(after, dtype=np.int16)
    changed = np.mean(np.abs(a - b))
    print(json.dumps({"hwnd": hwnd, "mean_pixel_change": round(float(changed), 2), "images": str(args.output.resolve())}))


if __name__ == "__main__":
    main()
