@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-omgeving ontbreekt. Zie README.md voor installatie.
  pause
  exit /b 1
)
echo Kies Shaman, Normal en de zone in Brave. Klik daarna op Enter.
echo De bot start zodra Move to Begin verschijnt. Houd F8 ingedrukt om te stoppen.
".venv\Scripts\python.exe" -m bot.watch
echo.
echo De bewaker is gestopt. Bekijk de gebeurtenissen in artifacts\runs.
pause
