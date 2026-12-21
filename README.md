# Azeroth Survivors bot

Lokale bot voor [Azeroth Survivors](https://wow.aethus.pl/) in Brave op Windows. Je kiest Shaman, Normal en de zone en opent de run. De bot probeert daarna **één run** in het zichtbare spelvenster. Hij start geen volgende zone of retry.

## Starten

1. Open de gewenste zone in Brave. Het scherm mag al `Move to Begin` tonen.
2. Dubbelklik op `start_bot.cmd` in deze map.
3. De bot brengt Brave naar voren. Als Windows dat niet toestaat, zet het spelvenster binnen 60 seconden zelf vooraan. Laat het venster zichtbaar tijdens de run.
4. Druk **F8** om te stoppen. De bot laat daarbij ingedrukte toetsen los.

Na een herkende overwinning of nederlaag gaat de bot naar de Armory, trekt nieuw gevonden uitrusting van een hogere tier aan en keert terug naar het hoofdmenu. Legendary krijgt voorrang; de bestaande vierdelige Earthfury-bonus wordt bij gewone upgrades beschermd. Daarna stopt hij, zodat jij de volgende zone kunt starten. Bij focusverlies laat hij toetsen los. Als het Codex-venster het spel bedekte, brengt hij Brave zelf terug; bij een ander venster wacht hij tot Brave weer vooraan staat. Elke run schrijft screenshots en `events.jsonl` naar een eigen map onder `artifacts/runs/`.

De bot gebruikt de bestaande browser-save en verandert talenten niet. Maak voor een proef zelf een save-export via het spelmenu. `.sav`-bestanden worden niet naar GitHub gepusht.

## Installatie

Installeer Python 3.14 en maak een virtuele omgeving:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Handmatig starten met een andere tijdslimiet:

```powershell
.venv\Scripts\python.exe -m bot.run --max-seconds 2700
```

Als de bot na een resultaat de Armory niet kon bijwerken, kun je de uitrustingsstap opnieuw uitvoeren vanaf het resultaat of het hoofdmenu met `.venv\Scripts\python.exe -m bot.equipment_flow`.

## Werking en status

De bot leest screenshots van het Brave-venster met OCR, herkent het beginscherm, level-up kaarten, schatkistkeuzes en eindmeldingen, kiest Shaman-spreuken op naam en zeldzaamheid, en geeft herkende Legendary-schatitems voorrang. Bij andere schatten weegt hij de zichtbare percentages voor maximale gezondheid, schade en critical strike mee. Hij volgt rode kistmarkeringen op de minimap tot 13:00 speeltijd en schakelt daarna over op rondlopen om de laatste bazen te overleven. Bij vermoedelijk water stuurt hij zijwaarts naar de oever; water vermijden gaat vóór kisten ophalen. OCR draait op 75% van de schermgrootte en de bewegingspulsen zijn kort, zodat nieuwe informatie sneller een actie kan veranderen. Alle toets- en muisinvoer is aan vensterfocus gebonden. Hij zoekt een bestaand venster met `Azeroth Survivors` en `Brave` in de titel.

Arathi Basin is de eerste proefzone. Een eerdere run op 21 december 2026 opende 11 caches, versloeg 3 guardians en 4 bazen, en verloor op 16:06. Een tweede run verloor rond 07:03. Daarin behandelde de waterherkenning de grijze Blacksmith-muren als water, waardoor de bot bij het gebouw bleef en geen extra kisten bereikte. De waterherkenning gebruikt nu ook de groenige tint van de rivier; dit verwijderde de foutieve waarschuwing op vijf opgeslagen beelden van die run. Dit moet nog tijdens een nieuwe run worden getest. De uitrustingsstap is na de tweede run vanaf het hoofdmenu opnieuw uitgevoerd; er was geen betere uitrusting beschikbaar. Een overwinning is nog niet aangetoond. De aanpak voor alle 13 campagnezones moet per zone met een volledige run worden gevalideerd; terrein, baasmechanieken en andere keuzevensters kunnen aanpassingen vragen. Heroic en een echte achtergrondmodus zijn latere fasen. De achtergrondmodus vraagt een andere besturing dan de huidige invoer naar het actieve Brave-venster.
