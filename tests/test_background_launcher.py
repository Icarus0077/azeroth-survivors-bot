"""Exercise the Windows starter without opening a browser or touching the bot profile."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "open_background_brave.ps1"
GAME = "https://wow.aethus.pl/"

STUBS = r"""
$ErrorActionPreference = 'Stop'
$global:running = $active
function Start-Process($FilePath, $ArgumentList) {
    Write-Host ('launch ' + ($ArgumentList -join ' '))
    $global:running = $true
    if ($ArgumentList -contains 'https://wow.aethus.pl/') { $global:missing = $false }
}
function Start-Sleep {}
function Invoke-RestMethod($Uri, $TimeoutSec) {
    if (-not $global:running) { throw 'Brave is closed' }
    switch -Wildcard ($Uri) {
        '*/json/version' { return @{webSocketDebuggerUrl='ws://127.0.0.1:9222/devtools/browser/test'} }
        '*/json/list' {
            if ($global:missing) { return ,@() }
            return ,@(
                @{type='page'; id='A1'; url='https://wow.aethus.pl/'}
                @{type='page'; id='B2'; url='about:blank'; title='about:blank'}
                @{type='page'; id='C3'; url='about:blank'; title=''; openerId='A1'}
                @{type='page'; id='D4'; url='https://example.com/'}
            )
        }
        '*/json/close/*' { Write-Host ('close ' + ($Uri -split '/')[-1]) }
        default { throw 'Unexpected request' }
    }
}
& .\open_background_brave.ps1
"""


@unittest.skipUnless(shutil.which("powershell"), "requires Windows PowerShell")
class LauncherTests(unittest.TestCase):
    def run_launcher(self, *, saved=False, active=False, missing=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(LAUNCHER, root / LAUNCHER.name)
            profile = root / "artifacts/background-brave"
            profile.mkdir(parents=True)
            (profile / "DevToolsActivePort").write_text("9222\n/devtools/browser/test")
            if saved:
                sessions = profile / "Default/Sessions"
                sessions.mkdir(parents=True)
                (sessions / "Session_123").touch()
            exe = root / "BraveSoftware/Brave-Browser/Application/brave.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            setup = f"$env:ProgramFiles = $PWD.Path; $active = ${active}; $global:missing = ${missing}\n"
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", setup + STUBS],
                cwd=root, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return [s for s in result.stdout.splitlines() if s.startswith(("launch ", "close "))]

    def test_first_launch_opens_only_the_game(self):
        launch, = self.run_launcher(missing=True)
        self.assertTrue(launch.endswith(" " + GAME))
        self.assertNotIn("about:blank", launch)

    def test_restored_game_reuses_tab_and_removes_only_old_placeholder(self):
        launch, close = self.run_launcher(saved=True)
        self.assertNotIn(GAME, launch)
        self.assertNotIn("about:blank", launch)
        self.assertNotIn("--new-window", launch)
        self.assertEqual(close, "close B2")

    def test_running_browser_keeps_all_tabs(self):
        self.assertEqual(self.run_launcher(saved=True, active=True), [])

    def test_running_browser_without_a_game_gets_one_game_tab(self):
        launch, = self.run_launcher(saved=True, active=True, missing=True)
        self.assertTrue(launch.endswith(" " + GAME))
        self.assertNotIn("about:blank", launch)
