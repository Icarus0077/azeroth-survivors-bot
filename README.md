# Azeroth Survivors bot

Lokale bot voor [Azeroth Survivors](https://wow.aethus.pl/) in Brave op Windows. Je kiest Shaman, Normal en de zone en opent de run. De bot probeert daarna **één run** in het zichtbare spelvenster. Hij start geen volgende zone of retry.

## Starten

1. Open de gewenste zone in Brave. Het scherm mag al `Move to Begin` tonen.
2. Dubbelklik op `start_bot.cmd` in deze map.
3. De bot brengt Brave naar voren. Als Windows dat niet toestaat, zet het spelvenster binnen 60 seconden zelf vooraan. Laat het venster zichtbaar tijdens de run.
4. Druk **Esc** om het spel te pauzeren. Zodra de bot het pauzescherm herkent, wacht hij tot je in het speltabblad op **Resume** klikt of opnieuw op **Esc** drukt. De tijdslimiet van 45 minuten loopt tijdens een pauze door.
5. Houd **F8** ingedrukt tot de bot stopt. Hij laat dan de ingedrukte toetsen los.

Na een herkende overwinning of nederlaag gaat de bot naar de Armory, trekt nieuw gevonden uitrusting van een hogere tier aan en keert terug naar het hoofdmenu. Legendary krijgt voorrang. De bot beschermt de bestaande vierdelige Earthfury-bonus bij gewone upgrades. Daarna stopt hij, zodat jij de volgende zone kunt starten.

Bij focusverlies of het wisselen van tabblad laat de bot toetsen los. Als Codex het spel tijdens het spelen bedekt, probeert de bot Brave terug te brengen. Bij een ander venster of een herkende pauze wacht hij tot je het spel weer vooraan zet. Elke run schrijft screenshots en `events.jsonl` naar een eigen map onder `artifacts/runs/`.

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

Als de bot na een resultaat de Armory niet kon bijwerken, kun je de uitrustingsstap opnieuw uitvoeren vanaf het resultaat, het hoofdmenu of de Armory met `.venv\Scripts\python.exe -m bot.equipment_flow`.

## Werking en status

De bot leest screenshots van het Brave-venster met OCR op 75% van de schermgrootte. Alle toets- en muisinvoer is aan vensterfocus gebonden. De bot zoekt een bestaand venster met `Azeroth Survivors` en `Brave` in de titel.

Bij level-ups en schatten krijgen herkende Legendary-kaarten voorrang. Als de bot Healing Wave voor de laatste vrije spreukplek kan leren, kiest hij die boven gewone upgrades. Hij geeft extra gewicht aan kortere cooldowns, een groter aanvalsgebied en een langere duur van spreuken en totems. Hij herkent bijvoorbeeld `+30% duration` op Searing Totem. Hij weegt ook de Shaman-spreuk, gezondheid, schade en critical strike mee. Bij upgrades telt het verschil tussen de oude en de nieuwe waarde. Zo levert een verandering van −15% naar −24% cooldowns 9 procentpunten winst op. De bot volgt rode kistmarkeringen op de minimap tot 13:00 speeltijd en schakelt daarna over op rondlopen om de laatste bazen te overleven.

### Gebouwen en water

Water en gebouwen ontwijken gaat vóór kisten ophalen. Bij een kist achter de speler draait de bot eerst en bekijkt hij de route opnieuw. Bij de smederij in Arathi Basin zoekt hij naar een gevel met deurposten en balken. Hij draait naar de vrijere kant en negeert kistmarkeringen tijdelijk. Als de minimap zwart wordt met de spelerspijl nog zichtbaar, probeert hij de laatste stap terug te zetten. Blijft hij binnen, dan zoekt hij naar gras door een opening en draait hij naar die uitgang.

Voor de rivier kijkt de bot naar de kleur van het water voor de speler en rond de voeten. Op de minimap let hij op een groenige strook vlak bij de spelerspijl. Op die manier kan hij ook bij slecht zicht al landinwaarts draaien. Bij een plotselinge waterwaarschuwing na een stap vooruit probeert hij die stap terug te zetten.

Staat de Shaman al in het water, dan onderbreekt de bot het zoeken naar kisten. Hij richt zich op de oever en loopt in korte stappen naar het land. Na iedere stap vergelijkt hij het terrein op de minimap. Als het terrein twee stappen lang niet verschuift, probeert hij schuin langs de rotsen uit het water te komen. De bot zoekt pas weer kisten na meerdere droge beelden en een wachttijd van twintig seconden. Bij een onleesbare minimap gebruikt hij de zichtbare omgeving. In `events.jsonl` staan de pogingen onder `river_escape` en een herkende terugkeer op het droge onder `river_exit`.

De herkenning is afgestemd op het zichtbare spelvenster in Arathi Basin. Een andere schermindeling, gevechtseffecten, andere gevels of een uitgang zonder zichtbaar gras kunnen de herkenning verstoren. Met `.venv\Scripts\python.exe -m unittest discover -s tests` kun je de tests uitvoeren zonder het spel te bedienen.

### Teststatus

Arathi Basin is de eerste proefzone. Een eerdere run bereikte 16:06 en versloeg vier bazen. De proef met gebouwherkenning op 21 december 2026 eindigde na 10:05 met acht geopende kisten, vijf guardians en twee verslagen bazen. De bot meldde geen binnenruimte, maar kwam in de rivier tussen de rotsen vast te zitten. Na een pauze op 09:29 is de bot bijgewerkt en hervat. De extra waarschuwing via de minimap is pas na afloop toegevoegd. Op het opgeslagen beeld van 07:18 kiest hij nu een bocht weg van de rivier. Dit moet nog in een nieuwe run worden bevestigd.

De volgende poging eindigde na 04:02 door War Stomp. De bot koos tijdens die run onder meer +18% area voor Magma Totem en +15% duration voor Searing Totem. De Armory-controle vond geen upgrades. Er was geen bevestigde waterinloop in die poging, dus het zelfstandig verlaten van de rivier is alleen met opgeslagen beelden en tests gecontroleerd. De voorrang voor Healing Wave op de laatste vrije plek en het filter voor felle gevechtseffecten zijn na afloop toegevoegd.

Een overwinning is nog niet aangetoond. De andere zones vragen afzonderlijke praktijktests. Heroic, de Windows-app en de achtergrondmodus zijn voor later.
