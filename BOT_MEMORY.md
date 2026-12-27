# Botgeheugen

Dit bestand bewaart de vaste wensen voor vervolgwerk. De bot bewaart zijn eigen bevindingen in `artifacts/bot_memory.json` en een diagnose per run in `artifacts/runs/<run>/summary.json`. De map `artifacts/` blijft lokaal.

## Vaste opdracht

- Shaman op Normal in alle 13 zones. De gebruiker kiest elke zone en klikt zelf op Enter. De achtergrondbewaker bestuurt daarna die ene run in Brave. Na de overwinning stopt hij, controleert uitrusting en wacht op de volgende zone.
- Versla elites en bazen één voor één in alle 13 zones: houd één gekozen doel vast tot een bevestigde kill voordat de bot het volgende doel kiest. De vier getimede bazen komen eerst wanneer ze verschijnen; versla daarna de eindbaas om de zone te winnen. Blijf tijdens aanvallen op afstand van de elite of baas, beweeg om hem heen en ontwijk rode en oranje aanvallen.
- Open kisten zodra `Gold ≥ cacheprijs`, zolang de route veilig is. Blijf binnen de speelzone; vermijd water, huizen, hekken, bomen, bergen, muren en hoeken. Gebruik een omleiding na een blokkade.
- Spreuken: Magma Totem, Healing Wave, Frost Shock en daarna Searing Totem. Geef Healing Wave en kortere cooldown voor genezing prioriteit. Sla Lightning Bolt over wanneer de voorkeursvaardigheden beschikbaar zijn. Kies extra doelwitten, gebied en totemduur. Nieuw doel: minstens 100 geplaatste totems in totaal per run, onderweg ongeveer elke 5 meter een totem in elke zone. Het spel plaatst totems automatisch; dit doel moet nog meetbaar en uitvoerbaar worden gemaakt in de bot.
- Uitrusting: Dragonslayer Ring en Quick Strike Ring, anders Blooddrinkers Band. Blackhand's Breath en Star of Mystaria of Talisman of Ephemeral Power. Magma Legendary amulet of Eye of Hakkar. Trek gevonden betere gewone en Legendary-uitrusting aan wanneer de run eindigt.
- Heroic en een Windows-app met start- en stopknoppen zijn wensen voor een latere versie.

## Diagnose bij een nieuwe melding

1. Lees de nieuwste `summary.json` en `events.jsonl` onder `artifacts/runs/`. Bekijk relevante opgeslagen beelden bij grensmeldingen, vastlopers, gemiste kisten en nederlagen.
2. Gebruik de logregels als feiten. Een nederlaag alleen bewijst de doodsoorzaak niet. Kijk naar tijdstippen, positie, beweging, gevaren en gezondheid voordat je een oorzaak noemt.
3. Verbeter de generieke route voor alle zones, voeg een gerichte test toe en controleer de hele testsuite. De bot schrijft na elke run zelf een diagnose en past de veiligheidsmarge per zone aan op basis van de vorige run.
4. Vraag de gebruiker alleen om ontbrekende informatie die niet uit logs of beelden te halen is. Start een live run pas wanneer de gebruiker dat vraagt. De afspraak is om afgeronde code naar de openbare GitHub-repository te pushen.

Het positiegeheugen wordt alleen hergebruikt bij een passende zone en minimap. Oudere logs bevatten geen betrouwbare kaartcoördinaten voor eerder geraakte plekken; hun grens-, obstakel- en kiststatistiek is wel in het lokale geheugen opgenomen.

De laatst geanalyseerde Feralas-run (`20261226-183533`) eindigde om 06:36: zes grensmeldingen, vier obstakelstops, nul geopende kisten en één verslagen baas. Het eindscherm noemt een melee-aanval van een Longtooth Runner als doodsoorzaak. Bij een bevestigde botsing tijdens een rode aanval ontbrak eerder een obstakelmarkering; die wordt nu wel opgeslagen. Een kist die op korte afstand niet dichterbij kwam, werd eerder voor twaalf seconden opgegeven; de bot probeert nu eerst twee korte omwegen. Een nieuwe run moet deze wijzigingen in het spel bevestigen.
