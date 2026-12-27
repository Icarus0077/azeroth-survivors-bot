"""Start one visible Brave run whenever the user enters a selected zone."""

from __future__ import annotations

import argparse
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time

import mss
import win32api

from bot.cdp import CdpSession, DEFAULT_PROFILE
from bot.keyboard import VK_F8
from bot.vision import Vision
from bot.window import capture_client, enable_dpi_awareness, find_game_window, game_is_foreground


def _stop_requested() -> bool:
    return bool(win32api.GetAsyncKeyState(VK_F8) & 0x8000)


class EntryGate:
    """Confirm a ready screen or an already active run on two frames."""

    def __init__(self, *, require_idle_screen: bool = False) -> None:
        self.armed = not require_idle_screen
        self.ready_frames = 0
        self.active_frames = 0

    def observe(self, state: str, *, active_run: bool = False) -> bool:
        if state == "ready":
            self.active_frames = 0
            if not self.armed:
                return False
            self.ready_frames += 1
            return self.ready_frames >= 2
        if state in {"main_menu", "armory", "armory_character", "victory", "defeat", "left_run"}:
            self.armed = True
        self.ready_frames = 0
        if not self.armed or not active_run:
            self.active_frames = 0
            return False
        self.active_frames += 1
        return self.active_frames >= 2

    def reset(self) -> None:
        self.ready_frames = 0
        self.active_frames = 0


def wait_for_entry(vision: Vision, *, require_idle_screen: bool = False,
                   session: CdpSession | None = None) -> int | CdpSession | None:
    """Read the foreground game without clicking, focusing it or pressing keys."""
    gate = EntryGate(require_idle_screen=require_idle_screen)
    with mss.MSS() as grabber:
        while not _stop_requested():
            try:
                hwnd = session if session is not None else find_game_window()
                if not game_is_foreground(hwnd):
                    gate.reset()
                    time.sleep(.35)
                    continue
                image = capture_client(hwnd, grabber)
                observation = vision.observe(image)
                active_run = ((observation.state == "playing" and observation.timer is not None
                               and observation.health is not None)
                              or (observation.state in {"level_up", "treasure"}
                                  and len(observation.cards) >= 3))
                if gate.observe(observation.state, active_run=active_run):
                    # The child checks focus again before sending input.
                    return hwnd
            except RuntimeError:
                if session is not None:
                    raise
                gate.reset()
            time.sleep(.35)
    return None


def play_one_run(max_seconds: int, *, profile: Path | None = None) -> tuple[int, str | None]:
    """Run the existing controller and forward its progress to the console."""
    command = [sys.executable, "-u", "-m", "bot.run", "--max-seconds", str(max_seconds)]
    if profile is not None:
        command.extend(("--background", "--profile", str(profile.resolve())))
    outcome: str | None = None
    # Windows otherwise writes redirected child output in the system code
    # page, while our reader expects UTF-8 (including OCR text in JSON).
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                          text=True, encoding="utf-8", errors="replace", bufsize=1) as process:
        assert process.stdout is not None
        for line in process.stdout:
            try:
                print(line, end="", flush=True)
            except UnicodeEncodeError:
                # The watcher's own output may also be redirected to a
                # legacy file. Keep parsing the original, unescaped record.
                print(line.encode("ascii", "backslashreplace").decode("ascii"),
                      end="", flush=True)
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("kind") == "end":
                outcome = record.get("outcome")
        return process.wait(), outcome


def _run_watcher(max_seconds: int, *, background: bool = False,
                 profile: Path = DEFAULT_PROFILE) -> None:
    enable_dpi_awareness()
    vision = Vision()
    require_idle_screen = False
    session = CdpSession.connect(profile, launch=True) if background else None
    try:
        print("Wacht in achtergrond-Brave op Enter." if background else
              "Wacht in Brave op Enter voor een zone. Houd F8 ingedrukt om te stoppen.", flush=True)
        while True:
            wait_args = {"require_idle_screen": require_idle_screen}
            if session is not None:
                wait_args["session"] = session
            hwnd = wait_for_entry(vision, **wait_args)
            if hwnd is None:
                print("Bewaker gestopt met F8.", flush=True)
                return
            print("Spelrun herkend in Brave. Bot start.", flush=True)
            code, outcome = (play_one_run(max_seconds, profile=profile) if background
                             else play_one_run(max_seconds))
            if outcome == "stopped_f8" or _stop_requested():
                print("Bot en bewaker gestopt met F8.", flush=True)
                return
            if code != 0 or outcome is None or outcome == "error":
                raise SystemExit("De run is onverwacht gestopt. Start de bewaker opnieuw na controle van de fout.")
            # A normal result has already left the ready screen. After a timeout,
            # wait for a fresh menu before accepting another ready screen.
            require_idle_screen = outcome == "timeout"
            print("Run afgerond. Wacht op jouw volgende Enter.", flush=True)
    finally:
        if session is not None:
            session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-seconds", type=int, default=45 * 60)
    parser.add_argument("--background", action="store_true", help="Use a dedicated Brave profile")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    args = parser.parse_args()

    # A second launcher would otherwise send input to the same Brave tab.
    lock_path = Path("artifacts/auto_start.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        if lock.seek(0, 2) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit("De bot wacht of speelt al in een ander venster.") from None
        try:
            _run_watcher(args.max_seconds, background=args.background, profile=args.profile)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    main()
