# Botgeheugen

De regels voor gevechten, totems, kisten en zonegrenzen gelden in alle 13 zones. Ze staan ook onder `user_goals` in het lokale bestand `artifacts/bot_memory.json`. De bot bewaart zijn bevindingen per zone en schrijft na elke run een diagnose in `artifacts/runs/<run>/summary.json`.

## Vaste opdracht

- Shaman op Normal in alle 13 zones. De gebruiker kiest elke zone en klikt zelf op Enter. De achtergrondbewaker bestuurt daarna die ene run in Brave. Na de overwinning stopt hij, controleert uitrusting en wacht op de volgende zone.
- Versla **één elite of baas tegelijk**. Kies pas na een bevestigde kill het volgende doel. Geef bij die keuze voorrang aan de vier getimede bazen zodra ze verschijnen. Versla daarna de eindbaas.
- Houd tijdens aanvallen afstand van de elite of baas. Blijf bewegen, ontwijk rode en oranje aanvallen en houd hetzelfde doel vast.
- Vlucht direct voor groepen, ook zonder geselecteerde elite of baas. Reageer op de melding midden in beeld, bijvoorbeeld `A pack hunts you!`. Onderbreek het zoeken naar kisten. Neem ook bij snel gezondheidsverlies meteen afstand, zelfs als de gezondheidsbalk nog bijna vol is.
- Wijk in alle zones al bij volle gezondheid uit voor grote rode vijandnamen op het speelveld en bij een nieuw geselecteerde Longtooth Runner. Eén blijvend portret is geen bewijs dat een vijand dichtbij blijft. Vlucht bij 8 procentpunt verlies binnen twee seconden, ook door meerdere treffers. Trek je onder 88% terug tot minstens 95%. Houd na snelle schade minstens vier seconden afstand, bij 55% of minder of `refuses to fall` minstens zes seconden. Draai na de eerste genezing niet direct terug de groep in.
- Blijf zo veel mogelijk tussen de recent geplaatste totems bewegen. Plaats de totems dichter bij elkaar met ongeveer 5 meter als richtafstand. Geef vluchten, veilige zonegrenzen en obstakels voorrang. Keer na gevaar terug naar de recente totems zodra dat veilig kan.
- Zoek kisten en open ze zodra `Gold ≥ cacheprijs` en de route veilig is. Hervat het zoeken na het gevecht of de omleiding.
- Blijf in **elke zone** binnen het speelveld. Vermijd randen en hoeken, ook tijdens het ontwijken, achtervolgen en ophalen van kisten. Loop om water, huizen, hekken, bomen, bergen en muren heen.
- Streef naar **minstens 100 totems in totaal per run**, onderweg ongeveer **één per 5 meter**. Het spel plaatst totems automatisch. ZoneGuide schat het aantal uit actieve totems en cooldowns en meet de afstand tussen waargenomen plaatsingen. De bot stuurt bij en kiest kortere cooldowns als hij achterloopt. Veiligheid en genezing gaan voor.
- Geef Healing Wave en een kortere cooldown voor genezing extra voorrang, ook op hoge rang. Leer daarnaast Magma Totem, Frost Shock en Searing Totem. Kies vaker een kortere cooldown voor de totems. Sla Lightning Bolt over wanneer de voorkeursvaardigheden beschikbaar zijn. Kies extra doelwitten, gebied en totemduur.
- Kies voor **Magma Totem** en **Searing Totem** na genezing en de nieuwe voorkeursvaardigheden eerst de meeste **extra doelwitten (+1 of meer)**. Kies bij gelijke aantallen, ook bij nul, de grootste toename van het **werkingsgebied (area)**. Kies daarna de grootste verkorting van de cooldown. Deze bonussen gaan voor schade en zeldzaamheid. Blijf één elite of baas tegelijk volgen. Het spel kiest de extra vijanden die de totems raken.
- Uitrusting: Dragonslayer Ring en Quick Strike Ring, anders Blooddrinkers Band. Blackhand's Breath en Star of Mystaria of Talisman of Ephemeral Power. Magma Legendary amulet of Eye of Hakkar. Trek gevonden betere gewone en Legendary-uitrusting aan wanneer de run eindigt.
- Heroic en een Windows-app met start- en stopknoppen zijn wensen voor een latere versie.

## Spelgegevens voor alle zones

De uitbreiding [ZoneGuide](addon/ZoneGuide/ZoneGuide.lua) hoort bij het aparte Brave-profiel. De starter maakt `artifacts/ZoneGuide.zip` voor installatie via **Options → AddOns**. Kijk in de log naar `zone_guide` met `active` op `true`. Alleen dan zijn kistposities, vijandposities en de totemschatting beschikbaar. Een rode minimapvlag wijst naar een bewaker. Bij ontbrekende metingen blijft `totems` in het verslag leeg. Gebruik altijd de nieuwste diagnose en vermeld of een resultaat gemeten, gesimuleerd of onbekend is.

De uitlezing gebruikt voor een gevecht het kenmerk van één specifieke vijand tot het spel diens dood meldt. Afstand nemen bij een aanval onderbreekt de achtervolging zonder van doel te wisselen. Ook zonder uitbreiding blijft de bot een met naam herkende elite zoeken wanneer de balk verdwijnt. Reageer op actieve waarschuwingen zoals `Get away` in het midden van het scherm. Oude chatregels mogen geen nieuwe vlucht veroorzaken.

De live test in Feralas op 27 december bevestigde dat ZoneGuide bij 90% interfaceschaal uitleesbaar is. Zoek de balk op schaal en controleer de volledige meting. Bij een herstart van de balk kunnen actieve totems al in de eerste telling staan. Tel die groep geen tweede keer. Gebruik de positie om een vastgelopen kist te herkennen, want meerdere kisten gaven hetzelfde nummer 65535.

Bij veel vastlopers controleer je ook het chatvak linksonder. In een eerdere run kwamen de bewegingstoetsen in `Say` terecht. De bot sluit dat vak met Escape zodra er alleen herhaalde bewegingstoetsen in staan. Bij betrouwbare ZoneGuide-posities gaan de actuele blokkades en dichtbij gelegen bekende randen voor. Ver van het startpunt zijn is op zichzelf geen grensmelding. Bij lage gezondheid moet de bot kunnen vluchten.

## Routes voor alle 13 zones

Gebruik de laatste drie afgeronde runs per zone uit het lokale geheugen. Kies voor het volgen van een elite, bewaker of baas 14 meter als minstens twee van die runs eindigden door een bevestigde melee-aanval. Kies anders 12 meter. Vergelijk alleen opeenvolgende metingen van dezelfde tegenstander. Bij snel afnemende afstand mag de bot al voor de eerste treffer uitwijken. De melding `approach_warning` is een voorspelling. De afstand tot gewone vijanden blijft onbekend.

Houd tijdens het vluchten het gevechtsdoel vast. Buig bij minstens 95% gezondheid na de eerste uitwijking waar mogelijk langs nabije totems, zonder op de baas af te lopen. Geef na zware schade de hele vluchttijd voorrang. Hervat een betaalbare kist na een korte omweg als de plek nog zichtbaar en bereikbaar is. Controleer in `summary.json` de afstand tot de laatste totem tijdens het gevecht los van de afstand tussen twee plaatsingen.

Controleer de twee regels voor groepsaanvallen in het midden van het speelveld vóór het volledig uitlezen van het scherm. Wijk bij een omsingeling ook op volle gezondheid direct uit. Kies een vrij pad schuin langs de groep, met aandacht voor de richting van de baas, aanvallen op de grond en bekende grenzen. Loop niet blind achteruit de groep in. Houd vier seconden na de laatste groepsmelding de kisten en de terugweg naar de totems ondergeschikt aan vluchten.

Herken ook bij een zeer snelle nadering van een baas of eindbaas het gevaar. Gebruik daarvoor alleen metingen van dezelfde tegenstander. In `events.jsonl` geeft `rush` een vermoedelijke snelle nadering aan. `swarm` geeft een groepswaarschuwing aan. Beide kunnen meermaals voorkomen bij dezelfde aanval. Controleer op de beelden en in de volgende posities of de Shaman werkelijk wegkomt.

De Feralas-proef `20261228-161106` eindigde na 07:28 door een volgens het spel ontwijkbare aanval van Alzzin the Wildshaper. De eerste baas viel op 04:33. Het eindscherm bevestigt 1.849 kills, acht elites, twee bewakers, één baas en zeven kisten. Er was één gemeten blokkade op 04:27 en geen grensmelding. ZoneGuide schatte 301 totems, met gemiddeld 9,31 meter tussen plaatsingen en 8,56 meter tot de laatste totem tijdens gemeten gevechtsbewegingen. Rond 07:20 begon de groepswaarschuwing. De afstand tot de baas zakte van 18,66 naar 4,07 meter zonder nieuwe naderingsmelding. De vier laatste gevaarbeelden tonen `Swarm surrounds you!`. Controleer bij de volgende proef of de bot tijdig langs de groep wegkomt en de tweede baas verslaat.

De bot kijkt één stap vooruit en kiest bij een gevecht of vlucht bij voorkeur de vrije boog naar binnen. Controleer de route ook bij een snelle rode of oranje waarschuwing. Houd afstand van het gekozen doel en draai bij een geblokkeerde vlucht zijwaarts weg. Vermijd achteruitlopen als een vijand of een bekende rand achter de speler ligt. Een verre kist blijft bereikbaar als de weg veilig is. Geef bij vergelijkbare kisten de route terug naar binnen voorrang.

Volg de afstand tussen de laatste zes gemeten plaatsingen ook na de honderdste totem. Gebruik de laatste plaatsing en nabije, recente plaatsingen om een korte boog te lopen, ook tussen twee spreuken in. ZoneGuide geeft geen precieze werkingsradius door. Het gemiddelde kan afwijken van 5 meter, ook doordat het spel meerdere totems tegelijk plaatst.

De Feralas-proef `20261228-154333` bevestigde dat de Shaman om 01:17 al bij volle gezondheid uitweek voor een Longtooth Runner. Toch eindigde de run na 05:14 door een melee-aanval van een Longtooth Runner. Het eindscherm bevestigt 954 kills, twee elites, één bewaker, geen baas en twee kisten. ZoneGuide schatte 149 totems met gemiddeld 15,38 meter over 71 metingen. Er waren geen gemeten blokkades of grensmeldingen. Tussen 05:08 en 05:12 waren er drie voorzorgsdraaien bij een mogelijk obstakel. De afstand tot de baas was bij 05:10 nog maar 7,06 meter. De afstand tot de Runner was onbekend.

Na deze proef mag de bot bij lage gezondheid op maximaal drie opeenvolgende beelden snel uitwijken. Controleer na de draai meteen opnieuw of er een vrije weg is. Houd bij twee even veilige vluchtroutes langs een baas de huidige looprichting aan. Controleer na een nederlaag ook de lokale `danger-*.png` van de laatste acht seconden. Een waarschuwing voor een Runner kan in opeenvolgende beelden over dezelfde vijand gaan. Tel de meldingen niet als afzonderlijke gevechten.

De Feralas-proef `20261228-152244` bevestigde de nieuwe voorkeuren live. Magma Totem kreeg +12% area op level 10 en +17% area op level 21. Searing Totem kreeg +2 targets op level 15. De volgende kaarten bevestigden respectievelijk rang 4, 7 en 2. Op level 13 ging Healing Wave met −19% cooldown en +20% genezing voor op +12% area. Er waren 18 keuzeschermen met totems. Tel de twee klikken op level 16 als één keuze. In deze proef verschenen geen extra targets voor Magma Totem en geen extra area voor Searing Totem.

De run eindigde na 08:08 door een melee-aanval van een Longtooth Runner. Het eindscherm bevestigt één baas, zes elites, twee bewakers en zes kisten. ZoneGuide schatte 265 totems en mat gemiddeld 9,78 meter over 119 afstanden. Er was één blokkademelding bij 01:48 en geen grensmelding.

De Feralas-proef `20261228-150730` eindigde na 07:04 door een melee-aanval van een Longtooth Runner. Eén baas en zes kisten zijn bevestigd. ZoneGuide schatte 243 totems en mat gemiddeld 9,84 meter over 110 afstanden. Er was één blokkademelding bij 02:27 en geen grensmelding.

Bij 02:31 koos de bot Searing Totem met +1 target. Bij 04:03 bevestigde de volgende kaart rang 5. Bij 04:36 koos hij Magma Totem met +12% area. Bij 05:18 ging Healing Wave met +8% genezing voor op een tweede +1 voor Searing Totem. Er werd geen +2 voor een totem herkend. Na de run is de extra voorrang voor area getest op 13 van de 18 schermen met totems. Op level 6 koos de nieuwe versie Magma Totem met +12% area boven Frost Shock met +1 target. Bij vijf schermen waren nog niet alle kaarten leesbaar. Controleer voortaan `offer_frame` bij elke herkende totemkaart en vergelijk de winst per kaart in `choices` met de keuze.

De Feralas-proef `20261228-143741` eindigde na 08:47 door een melee-aanval van een Sprite Darter. Het eindscherm bevestigt 2.226 kills, 12 elites, vier bewakers, twee bazen en zeven kisten. Eén gemeten blokkade om 07:26 was om 07:37 voorbij. Er waren geen grensmeldingen of sprongen. De Shaman vluchtte bij groepsmeldingen, maar raakte rond 08:37 omsingeld. Een vluchtpoging bewijst geen veilige uitweg.

ZoneGuide schatte 274 totems en mat gemiddeld 12,54 meter tussen 120 waargenomen plaatsingen. De korte bocht `totem_orbit` kwam in deze proef geen enkele keer voor. Controleer bij de volgende proef apart de afstand tot de laatste totem tijdens een gevecht en de afstand tussen plaatsingen. Die twee metingen hebben een verschillende betekenis.

De levensbalk veranderde tijdens de run van breedte. Op het beeld van 00:30 las het vaste meetvak 75% bij een volle balk. Bepaal de breedte per beeld aan de hand van de blauwe balk. Lees een onduidelijke bonus van Healing Wave afzonderlijk na, zoals op level 27. Tel een herhaald amuletvenster bij dezelfde aankoop één keer. Benut bij een gewone vervanging eerst een vrije plek als die beschikbaar is. De opgegeven favoriete sieraden houden voorrang. Deze correcties zijn na de proef op opgeslagen beelden en met automatische tests gecontroleerd. De twee amuletvensters tijdens de run zijn niet aantoonbaar zelfstandig afgehandeld.

De Feralas-proef `20261227-193731` eindigde na 09:49 door een melee-aanval van een Longtooth Runner. De bot las om 09:44 `A pack hunts you!` en activeerde toen geen vlucht. De vier eerdere blokkades waren al voorbij. De gemiddelde gemeten totemafstand was 9,51 meter. Gebruik dit als vergelijking bij de volgende proef.

Bij het opnieuw uitlezen van het beeld van 09:44 koos de aangepaste bot direct een vluchtroute. Controleer bij nieuwe proeven de meldingen `escape_warning`, `melee_warning` en `health_warning`, de beweging rond de totems (`totem_orbit`) en de werkelijke afstand tussen plaatsingen.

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
