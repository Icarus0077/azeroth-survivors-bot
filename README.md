# Azeroth Survivors bot

Lokale bot voor [Azeroth Survivors](https://wow.aethus.pl/) in Brave op Windows. Je kiest Shaman, Normal en de zone. Zodra jij op **Enter** klikt, speelt de bot die run. In de achtergrondmodus kun je tijdens het spelen andere apps gebruiken. Na het resultaat wacht hij op de volgende zone die jij kiest.

## Starten

1. Dubbelklik één keer op [start_background_bot.cmd](start_background_bot.cmd). Dit start eerst het aparte Brave-profiel, laat bestaande tabbladen herstellen en opent `https://wow.aethus.pl/` alleen als er nog geen speltabblad is. Daarna starten Python en de bewaker. Bij meerdere herstelde speltabbladen kiest de bewaker het enige zichtbare tabblad; als die keuze niet duidelijk is, vraagt hij je het gewenste tabblad te activeren. Controleer of daarin je huidige save staat. Als die ontbreekt, importeer je save via **Options → Saves → Import Save** in dit profiel.
2. Kies in dat Brave-venster Shaman, Normal en een zone. Klik op **Enter**. Zodra `Move to Begin` verschijnt, start de bot de run. Je hoeft de bot voor de volgende zone niet opnieuw te starten.
3. Je kunt Brave tijdens de run achter andere vensters laten staan en andere apps gebruiken. Laat Brave en het speltabblad open. Druk **Esc** om het spel te pauzeren; de bot wacht dan tot je op **Resume** klikt of opnieuw op **Esc** drukt. De tijdslimiet van 45 minuten loopt tijdens een pauze door.
4. Houd **F8** ingedrukt om de bot en de bewaker te stoppen. De bot laat dan de ingedrukte toetsen los.

Na een herkende overwinning of nederlaag gaat de bot naar de Armory, trekt nieuw gevonden uitrusting van een hogere tier aan en keert terug naar het hoofdmenu. Legendary krijgt voorrang. De bot beschermt de bestaande vierdelige Earthfury-bonus bij gewone upgrades. De besturing stopt na die run en de bewaker wacht op jouw volgende klik op **Enter**. Hij klikt zelf niet op **Again** of **Enter**.

In de achtergrondmodus bestuurt de bot alleen het spel in het aparte Brave-profiel. Hij brengt Brave niet naar voren en gebruikt jouw muis of toetsenbord in andere apps niet. Elke run schrijft screenshots en `events.jsonl` naar een eigen map onder `artifacts/runs/`.

De bot schrijft na elke run ook `summary.json` in die runmap. Dat bestand noemt herhaalde grensmeldingen, botsingen, kistproblemen en het resultaat op basis van de log, zonder een doodsoorzaak te raden. `artifacts/bot_memory.json` bewaart deze diagnoses en bevestigde blokkades per zone tussen runs. Eerdere grens- of bergplekken worden alleen geladen als de minimap bij dezelfde zone en startomgeving past; anders begint een nieuwe lokale kaart. Na een problematische run vergroot de bot voor die zone tijdelijk de marge rond bekende grenzen en obstakels. Bestaande logs kun je opnieuw analyseren met `.venv\Scripts\python.exe -m bot.memory --backfill artifacts\runs`. De vaste wensen staan in [BOT_MEMORY.md](BOT_MEMORY.md).

Bij een kist op korte afstand die niet dichterbij komt, probeert de bot nu twee korte omwegen voordat hij die kist tijdelijk overslaat. Na een nederlaag leest hij de aanval en vijand onder `KILLED BY` op het eindscherm en neemt die in de runanalyse op als ze leesbaar zijn.

Het aparte profiel bewaart zijn eigen browser-save en de bot verandert talenten niet. Maak voor een proef zelf een save-export via het spelmenu. `.sav`-bestanden en het Brave-profiel worden niet naar GitHub gepusht. De oude focusgebonden modus blijft beschikbaar via [start_bot.cmd](start_bot.cmd).

## Installatie

Installeer Python 3.14 en maak een virtuele omgeving:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

De achtergrondbewaker starten met een andere tijdslimiet per run:

```powershell
.venv\Scripts\python.exe -m bot.watch --background --max-seconds 2700
```

De oude, focusgebonden bewaker starten:

```powershell
.venv\Scripts\python.exe -m bot.watch --max-seconds 2700
```

Een al geopende run direct starten kan met `.venv\Scripts\python.exe -m bot.run --background`. Start de bewaker niet twee keer. Een tweede exemplaar meldt dat de bot al wacht of speelt.

Als de bot na een resultaat de Armory niet kon bijwerken, kun je de uitrustingsstap opnieuw uitvoeren vanaf het resultaat, het hoofdmenu of de Armory met `.venv\Scripts\python.exe -m bot.equipment_flow`.

## Werking en status

De bot leest screenshots van het speltabblad met OCR op 75% van de schermgrootte. In de achtergrondmodus gaan toets- en muisacties via de lokale Brave-debugverbinding naar dat tabblad, zonder Windows-focus over te nemen. De groene balk bij het portret bepaalt de gezondheid; het paarse getal onderaan is ervaring.

Bij level-ups leert de bot eerst de ontbrekende voorkeursspreuken. Zolang die vier niet compleet zijn, tellen Epic en Legendary niet mee als zeldzaamheidsbonus en kiest de bot bij andere aanbiedingen liever een bestaande spreukupgrade dan een nieuwe spreuk die een plek bezet. Daarna tellen zeldzaamheid en de inhoud van de upgrades weer mee. Bij schatten gaan de opgegeven voorkeursitems voor; anders krijgen Legendary-kaarten voorrang. Hij geeft extra gewicht aan `+1 targets`, ook op totems, kortere cooldowns, een groter aanvalsgebied en een langere duur van spreuken en totems. Hij telt ook expliciete bonussen voor schade, genezing, gezondheid en critical strike mee. Zo herkent hij `+18% damage` op Searing Totem en `+9% healing` op Healing Wave. Gewone beschrijvingen zoals `strikes 2 targets` tellen niet als extra doelwit. Bij upgrades telt het verschil tussen de oude en de nieuwe waarde. Zo levert een verandering van −15% naar −24% cooldowns 9 procentpunten winst op. In alle 13 zones zoekt de bot kisten achter rode minimapmarkeringen zodra `Gold ≥ cacheprijs`. Op grotere afstand houdt hij de looptoets ingedrukt. Vlak bij de kist loopt en draait hij in kleine stappen totdat hij eroverheen loopt; daarna kiest hij de gewenste upgrade op het schatscherm. Is de prijs hoger, dan wacht hij op meer Gold. Bij kort onleesbare cijfers gebruikt hij maximaal vijftien seconden de laatste HUD-waarden; na een geopende kist wacht hij op de nieuwe prijs. Een level-up telt niet meer als zes seconden zonder vooruitgang naar een kist. Bij minder dan 40% HP, een actieve baas of een omgevingsgevaar stopt het kistzoeken tijdelijk. In `events.jsonl` staan `cache_budget`, `cache_seek`, `cache_stuck` en `cache_opened`, met Gold en prijs bij het zoeken. Onder 72% HP verlaat de bot tijdelijk het gevecht totdat hij minstens 90% HP heeft. Ook tijdens herhaalde grondaanvallen blijft deze herstelstand actief. Nieuwe Healing Wave, vroege rangen en kaarten met kortere Healing Wave-cooldown krijgen voorrang, ongeacht de zone of zeldzaamheid van een aanvalskaart.

Bij nieuwe spreuken is de volgorde **Healing Wave → Magma Totem → Frost Shock → Searing Totem**. Kortere Healing Wave-cooldown gaat altijd voor. Een kleine extra healing-bonus op rang 8 of hoger krijgt geen automatische voorrang boven een grote verbetering voor schade of aanvalsgebied. Lightning Bolt wordt overgeslagen zodra een van deze vier spreuken op dezelfde level-up beschikbaar is, ook als Lightning Bolt Legendary is. Voor ringen zoekt de bot Master Dragonslayer's Ring en Quick Strike Ring; Blooddrinker's Band is de vervanger totdat Quick Strike beschikbaar is. Voor trinkets kiest hij Blackhand's Breadth en daarna Star of Mystaria of Talisman of Ephemeral Power. Voor het amulet kiest hij Amulet of the Ancients (de Magma Totem-Legendary) of The Eye of Hakkar. De genoemde schatten gaan vóór andere Legendary-aanbiedingen. De bot herkent ook de verkorte namen die OCR op kaarten leest.

Het spel plaatst Magma Totem en Searing Totem automatisch. In alle 13 zones is het doel minstens 100 totems per run, met ongeveer één plaatsing per 5 meter. De bot bewaart deze doelen samen met de wensen voor gevechten, kisten en zonegrenzen onder `user_goals` in `artifacts/bot_memory.json`. Hij vult ontbrekende doelen aan bij het laden en behoudt bestaande voorkeuren. De bot kan het aantal plaatsingen en de onderlinge afstand nog niet betrouwbaar meten of afdwingen.

De bot probeert beide totemspreuken vroeg te leren. Vanaf spelminuut 4, 8 en 12 krijgen kortere cooldowns en langere duur steeds meer gewicht. Een grote totemverbetering kan dan een minder nuttige Legendary-aanvalskaart verslaan. Bij weinig gezondheid blijft overleven voorgaan. De `card`-regels in `events.jsonl` bevatten de spelklok voor controle van deze keuzes.

Bij een zichtbare levensbalk van een elite houdt de bot die vijand in focus. Hij loopt in korte bogen om in de buurt te blijven en onderbreekt het zoeken naar kisten. Na een herkende killmelding gaat hij door naar de volgende elite of kist. Als de balk zonder killmelding verdwijnt, wacht hij zes seconden voordat hij verdergaat. Gebouwen en water ontwijken blijft voorgaan. Een elite zonder zichtbare balk kan hij nog niet gericht volgen.

Een al aangevochten elite maakt de bot eerst af. Staat er daarna genoeg Gold op de teller en ziet hij een kist op de minimap, dan haalt hij die op vóór hij een nieuwe elite kiest. Deze regel geldt in alle zones; een getimede baas en directe gevaren blijven voorgaan. Zo onderbreekt een nieuwe Feralas-elite de laatste stappen naar een betaalbare kist niet meer.

Voor elke van de 13 zones volgt de bot de vier getimede bazen in volgorde, daarna de eindbaas. Hij herkent de zone op het `Move to Begin`-scherm en de baas aan de spelklok en zijn naam op de levensbalk. Zodra een baas verschijnt, stopt het kistzoeken. Na het eerste contact houdt hij die baas als huidig baasdoel, ook wanneer de levensbalk tijdelijk een elite of teruggekeerde eerdere baas toont. Pas na een bevestigde verslagen-melding schakelt hij naar de volgende baas. Tijdens verkennen, zoeken en vechten loopt de bot door terwijl hij bijstuurt, ook tijdens het lezen van het volgende screenshot. De spreuken van het spel, waaronder Magma Totem, blijven tijdens dat lopen automatisch actief. Na een bevestigde kill kan hij weer kisten en elites aanpakken tot de volgende baas arriveert. Verschijnt een van de vier eerdere bazen later opnieuw met een levensbalk, dan verslaat de bot hem opnieuw en hervat daarna de normale volgorde. De vijfde baas levert de overwinning op. De namen en tijden staan in [de zonebossentabel](https://azerothsurvivors.org/wiki/bosses/). `events.jsonl` legt `boss_route`-gebeurtenissen vast met `due`, `engaged`, `defeated`, `returned` en `defeated_again`.

De spelklok krijgt een plausibiliteitscontrole: een verkeerde OCR-lezing zoals `60:00` vlak na de start activeert geen baas. Wanneer een baas wel aan de beurt is maar niet zichtbaar, verkent de bot met rechte stukken en afwisselende bochten. Zo blijft hij niet doorlopend in dezelfde richting om een paal of boom draaien. Tot de geplande baastijd kan hij kisten en elites blijven zoeken.

### Gebouwen en water

Water en gebouwen ontwijken gaat vóór kisten ophalen. Bij een kist achter de speler draait de bot eerst en bekijkt hij de route opnieuw. Bij de smederij in Arathi Basin zoekt hij naar een gevel met deurposten en balken. Hij draait naar de vrijere kant en negeert kistmarkeringen tijdelijk. Als de minimap zwart wordt met de spelerspijl nog zichtbaar, probeert hij de laatste stap terug te zetten. Blijft hij binnen, dan zoekt hij naar gras door een opening en draait hij naar die uitgang.

Bij bomen, bergen, muren, hekken en andere vaste obstakels vergelijkt de bot opeenvolgende minimapbeelden. Als een voorwaartse stap helemaal geen verplaatsing oplevert, gaat hij direct achteruit en neemt hij een ruime omweg. Bij een kleine maar niet nul verplaatsing controleert hij nog een stap. De omweg draait grotendeels opzij en richt zich daarna niet meteen weer op de blokkade. Mislukt hij, dan probeert de bot een langere route en vervolgens de andere kant. Hij onthoudt tijdelijk de plaats van een botsing en stuurt weg voordat hij er opnieuw tegenaan loopt, ook bij een andere aanlooprichting. Water en gebouwen houden voorrang; bij een rode of oranje aanval draait hij na een botsing eerst van de blokkade af. Een betaalbare kist blijft beschikbaar na de omweg. Dit is lokaal geheugen op basis van beweging; de bot herkent nog geen afzonderlijke boom of berg op afstand. In `events.jsonl` staan `obstacle_stall`, `obstacle_recovery`, `navigation_mark` en `memory_avoidance`.

Bij de rand van de speelzone gaat een nieuwe waarschuwing vóór kisten en bazen. Tijdens het verlaten van een hoek veroorzaakt één vastgelopen voorwaartse stap meteen een nieuwe poging. Een zichtbaar gebleven oude waarschuwing in de chat telt zonder nieuwe botsing niet opnieuw. De bot bewaart de bekende grens als een lokale strook op zijn minimap en draait al vóór een herhaalde botsing weg wanneer zijn route daarheen leidt. Ook vastlopers tijdens rode aanvallen worden als blokkade opgeslagen. Dit werkt in alle zones zolang de minimap zijn positie kan volgen.

Voor de rivier kijkt de bot naar de kleur van het water voor de speler en rond de voeten. Op de minimap let hij op een groenige strook vlak bij de spelerspijl. Op die manier kan hij ook bij slecht zicht al landinwaarts draaien. Bij een plotselinge waterwaarschuwing na een stap vooruit probeert hij die stap terug te zetten.

Als hij bij de oever herhaaldelijk naar dezelfde kant beweegt zonder op de minimap van plaats te veranderen, stapt hij eerst terug voordat hij opnieuw een droge route zoekt. Dit voorkomt dat de oevercorrectie minutenlang op dezelfde plek blijft hangen. `bank_stall` en `bank_retrace` leggen dat herstel vast. Kisten blijven beschikbaar zodra de bot weer veilig op land beweegt.

Staat de Shaman al in het water, dan onderbreekt de bot het zoeken naar kisten. Hij richt zich op de oever en loopt in korte stappen naar het land. Na iedere stap vergelijkt hij het terrein op de minimap. Als het terrein twee stappen lang niet verschuift, probeert hij schuin langs de rotsen uit het water te komen. Draaistappen bij de oever zijn kort zodat hij niet steeds voorbij de droge richting draait. Na drie draaipogingen zet hij een korte stap naar zichtbaar droog terrein of achteruit en meet opnieuw. Na drie beelden zonder waterwaarschuwing én bevestigde verplaatsing verlaat hij de riviermodus, ook wanneer de rivier nog naast hem op de minimap staat en rotsen grijs lijken. De bot zoekt pas weer kisten na de veiligheidswachttijd. Bij een onleesbare minimap gebruikt hij de zichtbare omgeving. In `events.jsonl` staan de pogingen onder `river_escape` en een herkende terugkeer op het droge onder `river_exit`.

### Zonegrenzen

In alle zones reageert de bot op `You cannot leave the battlefield`, ook wanneer de kleine chattekst afgekapt is. Hij loopt terug en gebruikt de minimappijl om in korte draaistappen ongeveer de tegenovergestelde richting te vinden. Als de pijl onleesbaar is, draait hij in drie korte stappen. Daarna loopt hij twaalf gecontroleerde stappen landinwaarts en blijft hij nog even weg van kisten en elites bij de grens. Een vastgelopen stap zonder nieuwe grensmelding behandelt hij als een boom of muur en neemt hij een andere omweg. Water, gebouwen en aanvalsvlakken blijven voorrang houden. De route is op de opgeslagen Feralas-beelden en met tests gecontroleerd; een nieuwe run moet het gedrag in het spel bevestigen.

### Rode en oranje aanvallen

Dezelfde beeldherkenning controleert bij elke baas rode en oranje aanvalsvlakken en smalle waarschuwingsringen rond de voeten. Een rode baan recht voor de speler wordt ook herkend voordat hij erin loopt. De bot laat de voorwaartse toets los zodra het nieuwe beeld een aanval, water of een gebouw toont. Bij een aanval in een lopende run doet hij meteen een ontwijkstap, vóór de langzamere tekstherkenning; op het volgende beeld leest hij de speltoestand weer. Hij wijkt eerst zo nodig kort achteruit, draait naar de vrijere kant en loopt daarna verder uit het vlak. Als een muur die ontwijkstap blokkeert, stapt hij terug en probeert hij een andere richting. Na vier veilige beelden pakt hij het zoeken naar kisten of het omcirkelen van elites weer op, tenzij hij nog in herstelstand is. Kleine vonken, dunne totemstralen en het oranje op zijn eigen uitrusting tellen niet mee. Water en gebouwen blijven voorgaan. De nieuwe muurreactie tijdens een aanval moet nog in een run worden bevestigd.

De herkenning is afgestemd op het zichtbare spelvenster in Arathi Basin. Een andere schermindeling, gevechtseffecten, andere gevels of een uitgang zonder zichtbaar gras kunnen de herkenning verstoren. Met `.venv\Scripts\python.exe -m unittest discover -s tests` kun je de tests uitvoeren zonder het spel te bedienen.

### Teststatus

De Feralas-run van 26 december 2026 eindigde om 03:29 na herhaalde grensmeldingen. Op een opgeslagen beeld las de oude tekstherkenning `u cannat leave the bat` en miste daarmee de waarschuwing. De nieuwe herkenning telt deze afgekorte melding wel. De bot draaide eerder slechts eenmaal kort terug en werd daarna opnieuw naar de rand gestuurd. De langere terugroute en tijdelijke blokkade van kist- en elite-zoekgedrag moeten nog live worden getest.

De volgende Feralas-run eindigde om 05:54. De log toont negen grensmeldingen en acht vastlopers tegen obstakels; beelden tonen een bergwand naast de rand. De nieuwe lokale kaart vermijdt eerder aangetroffen grens- en bergplekken, ook wanneer een baas of kist verderop ligt. Na vastlopen draait de bot verder opzij voordat hij weer vooruit loopt. Dit is met tests gecontroleerd; een nieuwe speelrun moet bevestigen of hij nu wegblijft van die plekken.

De twee Feralas-runs van 24 december 2026 eindigden in een nederlaag. In de tweede koos de bot Healing Wave bij 14 van 15 aanbiedingen, maar op het eindscherm stonden nul geopende caches ondanks 933 Gold en een cacheprijs van 20. De beelden tonen dat hij herhaaldelijk bij een stenen muur terechtkwam. De log bevat 16 grensherstelpogingen en meerdere keren `cache_stuck` direct na een level-up. De wijzigingen hierboven zijn tegen deze gebeurtenissen en met unit-tests gecontroleerd; een nieuwe speelrun is nodig om te zien of hij nu langer overleeft en kisten opent. Een run zonder nederlaag kan de bot nog niet aantonen.

Arathi Basin is de eerste proefzone. Een eerdere run bereikte 16:06 en versloeg vier bazen. De proef met gebouwherkenning op 21 december 2026 eindigde na 10:05 met acht geopende kisten, vijf guardians en twee verslagen bazen. De bot meldde geen binnenruimte, maar kwam in de rivier tussen de rotsen vast te zitten. Na een pauze op 09:29 is de bot bijgewerkt en hervat. De extra waarschuwing via de minimap is pas na afloop toegevoegd. Op het opgeslagen beeld van 07:18 kiest hij nu een bocht weg van de rivier. Dit moet nog in een nieuwe run worden bevestigd.

De volgende poging eindigde na 04:02 door War Stomp. De bot koos tijdens die run onder meer +18% area voor Magma Totem en +15% duration voor Searing Totem. De Armory-controle vond geen upgrades. Er was geen bevestigde waterinloop in die poging, dus het zelfstandig verlaten van de rivier is alleen met opgeslagen beelden en tests gecontroleerd. De voorrang voor Healing Wave op de laatste vrije plek en het filter voor felle gevechtseffecten zijn na afloop toegevoegd.

Een overwinning is nog niet aangetoond. De andere zones vragen afzonderlijke praktijktests. Heroic en de Windows-app zijn voor later. De eerste achtergrondproef in Arathi Basin is na 01:11 afgebroken om een fout in de gezondheidsmeting te herstellen. In de tweede proef liep de spelklok van 02:12 naar 02:18 terwijl Verkenner voor Brave stond. Een volledige achtergrondrun moet nog worden getest.

De tweede achtergrondproef eindigde na 06:58. De Armory-stap vond toen door zachte badge-randen maar zeven van de tien uitgeruste vakken. De detectie is daarna met screenshots uit beide Brave-profielen gecorrigeerd en herkent nu alle tien vakken; een volgende run moet het automatisch equippen opnieuw bevestigen.

De nieuwe focus op één elite is gecontroleerd met opgeslagen beelden van Rumbling Exile en met tests. De nederlaag op 21 december bij 06:28 leidde eerst tot een verkeerde interpretatie van `4/303` onderaan: dat is ervaring, geen HP. De proef op 22 december maakte dat zichtbaar doordat de bot zich bij een volle groene balk telkens terugtrok. De bot leest nu de groene levensbalk naast het portret. De verbeterde keuzes, terugtocht en oranje waarschuwing moeten tijdens een nieuwe live run nog worden bevestigd.

De baasroute is gecontroleerd tegen opgeslagen Arathi-beelden: Kovork wordt om 04:00 herkend en om 04:14 als verslagen bevestigd; Nimar the Slayer wordt om 07:14 herkend en om 07:17 als verslagen bevestigd. De live run die deze beelden leverde, gebruikte nog de vorige botversie en eindigde om 11:29. Bij de uitrustingsstap werd de eerste klik op Main Menu niet gevolgd door een herkend menu. De bot probeert die resultaatknop nu tot drie keer en logt de laatst geziene schermstatus bij een timeout. De nieuwe route, de Lightning Bolt-uitsluiting en deze menustap gelden vanaf de volgende run en moeten daar live worden bevestigd.

In de daaropvolgende Arathi-run verschenen meerdere `BATTLEGROUND CACHE`-schermen wanneer de Shaman over kisten liep. Kovork werd ook verslagen, maar zijn centrale killmelding was door gevechtseffecten onleesbaar en de bot bleef hem zoeken. De aanvullende herkenning van zijn laatste kreet samen met de buitmelding en de Gold/Cache-controle zijn op beelden uit deze run gecontroleerd. De lopende run gebruikt nog de eerder gestarte code; de aanpassingen gelden vanaf de volgende run.
