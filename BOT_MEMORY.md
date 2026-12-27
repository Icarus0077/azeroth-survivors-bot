# Botgeheugen

De regels voor gevechten, totems, kisten en zonegrenzen gelden in alle 13 zones. Ze staan ook onder `user_goals` in het lokale bestand `artifacts/bot_memory.json`. De bot bewaart zijn bevindingen per zone en schrijft na elke run een diagnose in `artifacts/runs/<run>/summary.json`.

## Vaste opdracht

- Shaman op Normal in alle 13 zones. De gebruiker kiest elke zone en klikt zelf op Enter. De achtergrondbewaker bestuurt daarna die ene run in Brave. Na de overwinning stopt hij, controleert uitrusting en wacht op de volgende zone.
- Versla **één elite of baas tegelijk**. Kies pas na een bevestigde kill het volgende doel. Geef bij die keuze voorrang aan de vier getimede bazen zodra ze verschijnen. Versla daarna de eindbaas.
- Houd tijdens aanvallen afstand van de elite of baas. Blijf bewegen, ontwijk rode en oranje aanvallen en houd hetzelfde doel vast.
- Zoek kisten en open ze zodra `Gold ≥ cacheprijs` en de route veilig is. Hervat het zoeken na het gevecht of de omleiding.
- Blijf in **elke zone** binnen het speelveld. Vermijd randen en hoeken, ook tijdens het ontwijken, achtervolgen en ophalen van kisten. Loop om water, huizen, hekken, bomen, bergen en muren heen.
- Streef naar **minstens 100 totems in totaal per run**, onderweg ongeveer **één per 5 meter**. Het spel plaatst totems automatisch. ZoneGuide schat het aantal uit actieve totems en cooldowns en meet de afstand tussen waargenomen plaatsingen. De bot stuurt bij en kiest kortere cooldowns als hij achterloopt. Veiligheid en genezing gaan voor.
- Kies Magma Totem, Healing Wave, Frost Shock en daarna Searing Totem. Geef Healing Wave en kortere cooldown voor genezing prioriteit. Sla Lightning Bolt over wanneer de voorkeursvaardigheden beschikbaar zijn. Kies extra doelwitten, gebied en totemduur.
- Uitrusting: Dragonslayer Ring en Quick Strike Ring, anders Blooddrinkers Band. Blackhand's Breath en Star of Mystaria of Talisman of Ephemeral Power. Magma Legendary amulet of Eye of Hakkar. Trek gevonden betere gewone en Legendary-uitrusting aan wanneer de run eindigt.
- Heroic en een Windows-app met start- en stopknoppen zijn wensen voor een latere versie.

## Spelgegevens voor alle zones

De uitbreiding [ZoneGuide](addon/ZoneGuide/ZoneGuide.lua) hoort bij het aparte Brave-profiel. De starter maakt `artifacts/ZoneGuide.zip` voor installatie via **Options → AddOns**. Kijk in de log naar `zone_guide` met `active` op `true`. Alleen dan zijn kistposities, vijandposities en de totemschatting beschikbaar. Een rode minimapvlag wijst naar een bewaker. Bij ontbrekende metingen blijft `totems` in het verslag leeg. Gebruik altijd de nieuwste diagnose en vermeld of een resultaat gemeten, gesimuleerd of onbekend is.

De uitlezing gebruikt voor een gevecht het kenmerk van één specifieke vijand tot het spel diens dood meldt. Afstand nemen bij een aanval onderbreekt de achtervolging zonder van doel te wisselen. Ook zonder uitbreiding blijft de bot een met naam herkende elite zoeken wanneer de balk verdwijnt. Reageer op actieve waarschuwingen zoals `Get away` in het midden van het scherm. Oude chatregels mogen geen nieuwe vlucht veroorzaken.

De live test in Feralas op 27 december bevestigde dat ZoneGuide bij 90% interfaceschaal uitleesbaar is. Zoek de balk op schaal en controleer de volledige meting. Bij een herstart van de balk kunnen actieve totems al in de eerste telling staan. Tel die groep geen tweede keer. Gebruik de positie om een vastgelopen kist te herkennen, want meerdere kisten gaven hetzelfde nummer 65535.

Bij veel vastlopers controleer je ook het chatvak linksonder. In een eerdere run kwamen de bewegingstoetsen in `Say` terecht. De bot sluit dat vak met Escape zodra er alleen herhaalde bewegingstoetsen in staan. Bij betrouwbare ZoneGuide-posities gaan de actuele blokkades en dichtbij gelegen bekende randen voor. Ver van het startpunt zijn is op zichzelf geen grensmelding. Bij lage gezondheid moet de bot kunnen vluchten.

## Routes voor alle 13 zones

De bot kijkt één stap vooruit en kiest bij een gevecht of vlucht bij voorkeur de vrije boog naar binnen. Controleer de route ook bij een snelle rode of oranje waarschuwing. Houd afstand van het gekozen doel en draai bij een geblokkeerde vlucht zijwaarts weg. Vermijd achteruitlopen als een vijand of een bekende rand achter de speler ligt. Een verre kist blijft bereikbaar als de weg veilig is. Geef bij vergelijkbare kisten de route terug naar binnen voorrang.

Volg de afstand tussen de laatste zes gemeten plaatsingen ook na de honderdste totem. Bij grote afstanden moeten kortere totemcooldowns en een eerdere bocht helpen. Genezing, een veilige route en het leren van de voorkeursvaardigheden blijven voorgaan. Het gemiddelde kan sterk afwijken van 5 meter, ook doordat het spel meerdere totems tegelijk plaatst.

De Feralas-proef `20261227-161234` duurde volgens het eindscherm 08:43. Er waren geen grensmeldingen, vier korte blokkades, zeven kisten en twee verslagen bazen. ZoneGuide schatte 343 totems en mat gemiddeld 9,49 meter over 157 afstanden. De laatste klap was een melee-aanval van een Longtooth Runner. De eerdere reactie op snel gezondheidsverlies en de ruimere voorbereidingstijd voor een grote totemafstand zijn na die proef toegevoegd en alleen offline getest. Gebruik de tijd op het eindscherm als een losse klokmeting daarvan afwijkt.

## Blokkades herkennen en omzeilen

Controleer bij elke stap de doorgang voor de Shaman, ook tijdens snel ontwijken. Draai bij pilaren, hekken, obstakels en steile hellingen naar de vrije kant. Houd die kant even aan. Controleer vóór een stap terug of de weg vrij is. Stuur opnieuw naar een nabije kist zodra de doorgang vrij is. Controleer de werkelijke verplaatsing tussen de meetmomenten, ook bij meerdere korte bewegingen tegen hetzelfde obstakel.

Een `obstacle_preview` is een voorzorgsactie. Tel alleen `obstacle_stall` als gemeten blokkade en bekijk het bijbehorende beeld `obstacle-*.png`. Controleer ook de laatste posities bij een nederlaag. Een herstart van de positiebalk kan de kaartcoördinaten en het aantal totems tegelijk terugzetten terwijl de teller van verslagen vijanden doorloopt. Laat de oude obstakels dan los.

De proef `20261227-163505` in Feralas eindigde bij 07:45 door War Stomp. De bot opende zes kisten, versloeg één baas en kreeg geen grensmeldingen. Bij 04:25, 04:41 en 05:09 kwam de bot na een blokkade weer los. De totemtelling was onvolledig. De extra herkenning van hellingen, kortere omweg bij een nabije kist en correctie voor de herstart van de kaart zijn daarna offline gecontroleerd. Op de drie blokkadebeelden en het beeld bij 07:37 liet de besturing de vooruittoets los. Volledig herstel na die acties is nog niet live bevestigd.

De Feralas-proef `20261227-190801` eindigde na 04:13 door Sacrifice van Zevrim Thornhoof. Elf van de twaalf blokkademeldingen kwamen van één liggende boomstam. Vanaf 00:07 kwam de Shaman daar nauwelijks vooruit. De gebruiker drukte rond 01:10 op spatie en toen kwam de Shaman los. De blokkade bij 02:34 was kort. Er gingen drie kisten open en er waren geen grensmeldingen.

Probeer in alle zones eerst de gewone omweg. Bij een herhaalde blokkade binnen 12 seconden op dezelfde plek mag de bot kort vooruit springen met spatie. Houd minstens 10 seconden tussen sprongen. Geef water, gebouwen, zonegrenzen en gevaar voorrang. Tel `obstacle_jump_attempts` als pogingen. Controleer de positie en de beelden na de sprong om te beoordelen of die hielp. Bij het offline teruglezen van de beelden koos de bot om 00:13 voor de sprong. Een automatische sprong is nog niet live bevestigd.

## Diagnose bij een nieuwe melding

1. Lees de nieuwste `summary.json` en `events.jsonl` onder `artifacts/runs/`. Bekijk relevante opgeslagen beelden bij grensmeldingen, vastlopers, gemiste kisten en nederlagen.
2. Gebruik de logregels als feiten. Een nederlaag alleen bewijst de doodsoorzaak niet. Kijk naar tijdstippen, positie, beweging, gevaren en gezondheid voordat je een oorzaak noemt.
3. Verbeter de generieke route voor alle zones, voeg een gerichte test toe en controleer de hele testsuite. De bot schrijft na elke run zelf een diagnose en past de veiligheidsmarge per zone aan op basis van de vorige run.
4. Vraag de gebruiker alleen om ontbrekende informatie die niet uit logs of beelden te halen is. Start een live run pas wanneer de gebruiker dat vraagt. De afspraak is om afgeronde code naar de openbare GitHub-repository te pushen.

Het positiegeheugen wordt alleen hergebruikt bij een passende zone en minimap. Oudere logs bevatten geen betrouwbare kaartcoördinaten voor eerder geraakte plekken; hun grens-, obstakel- en kiststatistiek is wel in het lokale geheugen opgenomen.

De Feralas-run `20261226-183533` eindigde na 06:36 met zes grensmeldingen, vier obstakelstops, nul geopende kisten en één verslagen baas. Het eindscherm noemt een melee-aanval van een Longtooth Runner als doodsoorzaak. Sinds die run slaat de bot ook botsingen tijdens rode aanvallen op en probeert hij twee korte omwegen bij een kist die niet dichterbij komt. Raadpleeg de nieuwste lokale diagnose voor de actuele resultaten.
