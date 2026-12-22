@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-omgeving ontbreekt. Zie README.md voor installatie.
  pause
  exit /b 1
)
echo De achtergrondbot opent een apart Brave-profiel.
echo Controleer je huidige save. Importeer die indien nodig via Options / Saves / Import Save.
echo Kies daarna Shaman, Normal en een zone en klik op Enter.
echo Je kunt tijdens de run andere vensters gebruiken; laat Brave open.
echo Houd F8 ingedrukt om de bot en deze bewaker te stoppen.
".venv\Scripts\python.exe" -m bot.watch --background
echo.
echo De bewaker is gestopt. Bekijk de gebeurtenissen in artifacts\runs.
pause
