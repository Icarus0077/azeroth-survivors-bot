@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-omgeving ontbreekt. Zie README.md voor installatie.
  pause
  exit /b 1
)
echo Start de gekozen zone in Brave en zet het spelvenster binnen 60 seconden vooraan.
echo Druk F8 om de bot te stoppen.
".venv\Scripts\python.exe" -m bot.run
echo.
echo De run is gestopt. Bekijk de gebeurtenissen in artifacts\runs.
pause
