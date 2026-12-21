@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-omgeving ontbreekt. Zie README.md voor installatie.
  pause
  exit /b 1
)
echo Kies Shaman, Normal en de zone in Brave. Klik daarna op Enter.
echo De bot start bij Move to Begin of sluit aan op een zichtbare, lopende run.
echo Houd F8 ingedrukt om de bot en deze bewaker te stoppen.
".venv\Scripts\python.exe" -m bot.watch
echo.
echo De bewaker is gestopt. Bekijk de gebeurtenissen in artifacts\runs.
pause
