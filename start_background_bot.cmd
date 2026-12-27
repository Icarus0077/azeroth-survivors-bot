@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python-omgeving ontbreekt. Zie README.md voor installatie.
  pause
  exit /b 1
)
echo Eerst wordt Brave met https://wow.aethus.pl/ geopend.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0open_background_brave.ps1"
if errorlevel 1 (
  echo Brave kon niet worden gestart. Python is niet gestart.
  pause
  exit /b 1
)
echo Brave staat klaar. Nu start de Python-bewaker.
".venv\Scripts\python.exe" addon\build.py
if not errorlevel 1 echo Voor kistposities en totemmetingen installeer je ZoneGuide.zip eenmalig via Options / AddOns.
echo Controleer je huidige save. Importeer die indien nodig via Options / Saves / Import Save.
echo Kies daarna Shaman, Normal en een zone en klik op Enter.
echo Je kunt tijdens de run andere vensters gebruiken; laat Brave open.
echo Houd F8 ingedrukt om de bot en deze bewaker te stoppen.
".venv\Scripts\python.exe" -m bot.watch --background
echo.
echo De bewaker is gestopt. Bekijk de gebeurtenissen in artifacts\runs.
pause
