# Azeroth Survivors bot

Lokale bot voor [Azeroth Survivors](https://wow.aethus.pl/) in Brave op Windows. Je kiest Shaman, Normal en de zone. Zodra jij op **Enter** klikt, speelt de bot die run. In de achtergrondmodus kun je tijdens het spelen andere apps gebruiken. Na het resultaat wacht hij op de volgende zone die jij kiest.

## Starten

1. Dubbelklik één keer op [start_background_bot.cmd](start_background_bot.cmd). De starter opent `https://wow.aethus.pl/` in het aparte Brave-profiel of gebruikt het bestaande speltabblad. Bij het herstellen van dit profiel sluit de starter oude lege `about:blank`-tabbladen zodra de spelpagina klaarstaat. In een al geopend profiel sluit hij geen tabbladen. Daarna starten Python en de bewaker. Bij meerdere herstelde speltabbladen kiest de bewaker het enige zichtbare tabblad. Als die keuze onduidelijk is, vraagt hij je het gewenste tabblad te activeren. Controleer of daarin je huidige save staat. Als die ontbreekt, importeer je save via **Options → Saves → Import Save** in dit profiel.
2. Installeer in dit profiel eenmalig **ZoneGuide** via **Options → AddOns → Install AddOns**. Selecteer `artifacts\ZoneGuide.zip` uit de botmap. De starter maakt dit bestand automatisch. De uitbreiding bevat alleen de [Lua-code](addon/ZoneGuide/ZoneGuide.lua) en het bijbehorende inhoudsbestand. Kies vervolgens Shaman, Normal en een zone en klik zelf op **Enter**. Bij `Move to Begin` neemt de bot de besturing over.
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

Bij level-ups leert de bot eerst de ontbrekende voorkeursspreuken. Tot die vier compleet zijn telt de zeldzaamheidsbonus niet mee. De bot kiest extra doelen, kortere cooldowns, meer bereik en langere duur. Ook bonussen voor schade, genezing, gezondheid en critical strike tellen mee. Hij vergelijkt bij upgrades de oude en de nieuwe waarde. Zo levert −15% naar −24% cooldowns 9 procentpunten winst op.
Een nog ontbrekende Frost Shock krijgt voorrang op een volgende Healing Wave-rang wanneer de gezondheid voldoende hoog is. Bij direct levensgevaar blijft Healing Wave voorrang houden.

Bij een zwak aanbod kan de bot tijdens een run maximaal drie keer **Reroll** gebruiken. Hij leest de zichtbare teller op het keuzescherm, bewaart minstens één kans voor een item en rolt een scherm hoogstens eenmaal opnieuw. Een aangeboden Healing Wave, andere voorkeursvaardigheid of gewenst sieraad houdt voorrang. Na de klik wacht hij op de nieuwe kaarten voordat hij er een kiest.
Een Common of Uncommon sieraad dat in dezelfde run al is gekozen, verdringt geen nieuw nuttig item alleen vanwege de voorkeursnaam.

### ZoneGuide en kisten

ZoneGuide leest de [uitbreidingsgegevens van het spel](https://github.com/HejAsh/azeroth-survivors-addon-skill/blob/main/addon_docs.md) en toont boven in beeld een kleine zwart-witte strook. De bot leest die uit dezelfde screenshots als de rest van het spel. De uitbreiding bedient het spel niet en schrijft geen save. Het ZIP-bestand is ook afzonderlijk te maken met `.venv\Scripts\python.exe addon\build.py`.

Controleer bij de eerste run in het botvenster of **ZoneGuide actief** verschijnt. Het logbestand bevat dan `zone_guide` met `active` op `true`. De bot zoekt de strook op de ingestelde interfaceschaal en controleert elke meting. Bij een ontbrekende of onleesbare strook gebruikt de bot geen oude coördinaten. Zonder de uitbreiding werken de visuele besturing, level-ups, waarschuwingen en uitrustingscontrole. Gericht zoeken naar kisten en het meten van totems vereisen de uitbreiding. De rode vlag op de minimap wijst naar een bewaker.

Als er geen actief gevecht of gevaar is en `Gold ≥ cacheprijs`, kiest de bot uit de twee dichtstbijzijnde kisten een veilige route. Na een korte uitwijking herkent hij tot tien seconden lang dezelfde kist aan haar plek als ZoneGuide die nog ziet. Hij wisselt als de andere route duidelijk korter is of als hij een blokkade ziet. Op vrij terrein kan hij tijdens een kleine stuurcorrectie al naar de kist lopen. Dichtbij stuurt hij met korte stappen.

Het spel opent de kist bij contact. De bot kiest dan de upgrade en wacht op de nieuwe prijs. Hij hergebruikt de laatste Gold- en prijsmeting maximaal vijftien seconden. Onder 88% gezondheid neemt de bot afstand tot hij minstens 95% heeft. De log bevat onder andere `cache_budget`, `cache_seek`, `cache_stuck` en `cache_opened`.

### Spreuken en uitrusting

Bij nieuwe spreuken is de volgorde **Healing Wave → Magma Totem → Frost Shock → Searing Totem**. Verkortingen van de cooldown van Healing Wave krijgen voorrang op totemupgrades. Onder 90% gezondheid kiest de bot bij upgrades Healing Wave ook als de bonus op de kaart onleesbaar is. Vanaf Healing Wave rang 3 geeft hij bij minstens 90% gezondheid de voorkeur aan extra doelwitten, meer area of kortere cooldowns voor totems boven een gewone verhoging van de genezing. Ook de schade of duur van een totem met een lagere rang dan Healing Wave krijgt dan voorrang. De bot slaat Lightning Bolt over zodra een van de vier voorkeursvaardigheden op dezelfde level-up beschikbaar is.

Voor ringen zoekt de bot Master Dragonslayer's Ring en Quick Strike Ring. Blooddrinker's Band is de vervanger totdat Quick Strike beschikbaar is. Voor trinkets kiest hij Blackhand's Breadth en daarna Star of Mystaria of Talisman of Ephemeral Power. Voor het amulet kiest hij Amulet of the Ancients (de Magma Totem-Legendary) of The Eye of Hakkar. De genoemde schatten gaan vóór andere Legendary-aanbiedingen. De bot herkent ook de verkorte namen die OCR op kaarten leest.

Het spel plaatst Magma Totem en Searing Totem automatisch. De doelen in `artifacts/bot_memory.json` zijn minstens 100 totems per run en ongeveer 5 meter tussen plaatsingen. Op vrij terrein loopt de Shaman korte bochten rond de laatste totems. Tijdens een gevecht kiest hij waar mogelijk de kant van de totems en houdt hij afstand van de vijand. Een uitweg bij gevaar, veilige zonegrenzen en obstakels gaan voor. ZoneGuide geeft de precieze werkingsradius van de totems niet door.

De schatting combineert wijzigingen in het aantal actieve totems met het opnieuw starten van cooldowns. `summary.json` bevat het geschatte totaal en de gemiddelde afstand tussen waargenomen plaatsingen. Gelijktijdige en gemiste plaatsingen kunnen de meting beïnvloeden. Zonder metingen staat er `null`.

Bij Magma Totem en Searing Totem kiest de bot eerst de meeste extra doelwitten en daarna de grootste toename van het werkingsgebied (**area**). Bij gelijke bonussen gaat een kaart met kortere cooldown voor. Verkorten beide kaarten de cooldown of doet geen van beide dat, dan geeft hij Magma tot rang 5 voorrang zolang Searing minstens dezelfde rang heeft. In andere gevallen vergelijkt hij de verkorting van de cooldown, de extra duur en de extra schade. Bij een onleesbare bonus op een totemkaart met rang probeert hij de oorspronkelijke kleuren opnieuw.

In `events.jsonl` vermeldt elke `card`-regel de spelklok en de gekozen kaart. Vergelijk de totembonussen van die keuze met de opties in `choices`. De log vermeldt de extra doelwitten en de winst in area, cooldown, duur en schade in procentpunten. Bij een herkende totemkaart verwijst `offer_frame` naar het lokale spelbeeld waarop de bot de keuze baseerde. Dat geldt ook als Healing Wave voorgaat.

Het runverslag vermeldt onder `totem_cards` de waargenomen aanbiedingen, de verstuurde klikken per totem en de tijd van de eerste upgradeklik. `distinct_ranks_clicked` telt een herhaalde klik op dezelfde rang maar één keer en bevat alleen leesbare rangen van vóór de upgrade. Controleer `highest_rank_shown` voor de hoogste rang die op een kaart van die spreuk is waargenomen. Na de laatste klik kan een volgende kaart uitblijven.

### Eén tegenstander tegelijk

ZoneGuide volgt één elite, actieve bewaker of baas aan de hand van de unieke code voor dat leven. Hierbij hebben levende getimede bazen voorrang zodra het vorige gevecht is afgerond. Een andere levensbalk of een korte onderbreking door gevaar wisselt het doel niet. Het spel kiest zelf de doelwitten van automatische spreuken. Gebiedsaanvallen kunnen daardoor andere vijanden raken.

De bot houdt normaal ongeveer 12 meter afstand. Hij kiest 14 meter als in minstens twee van de laatste drie afgeronde runs in dezelfde zone de laatste klap een melee-aanval was. Hij beoordeelt dat opnieuw bij elke start. Twee metingen van hetzelfde doel laten zien hoe snel de afstand afneemt. De bot kijkt daarmee tot 0,8 seconde vooruit, met maximaal 5 meter extra marge. Bij dreigend contact kan hij al bij volle gezondheid uitwijken. De log vermeldt dan `approach_warning`. Voor gewone vijanden zonder positie gebruikt hij nog steeds het spelbeeld.

Zodra een waarschuwing verdwijnt en de gezondheid minstens 95% is, kan de bot na de eerste uitwijking een bocht langs recente totems maken. Na zware schade houdt hij eerst de volledige vluchttijd aan. In `summary.json` staat onder `combat` de gekozen richtafstand, het aantal naderingswaarschuwingen en de gemiddelde afstand tot de laatste totem tijdens gemeten gevechtsbewegingen. Onder `totems` staat de afstand tussen opeenvolgende plaatsingen.

Zonder ZoneGuide zoekt de bot na zes seconden zonder levensbalk verder naar dezelfde herkende naam tot een nieuwe melding de dood bevestigt. Als de tekstherkenning die melding mist, kan dit zoeken lang duren. Een onbekende levensbalk zonder herkenbare naam kan de bot alleen kort volgen.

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

In alle zones reageert de bot op `You cannot leave the battlefield`, ook wanneer de kleine chattekst afgekapt is. Hij markeert de plek meteen, stapt terug en zoekt met de minimappijl een richting naar binnen. Met ZoneGuide herbeoordeelt hij na vier stappen of hij zijn route kan hervatten. Zonder positiegegevens duurt dit twaalf stappen. Bij het vrij verkennen stuurt hij met ZoneGuide vanaf 36 meter van het startpunt terug naar binnen. Een doel kan verder liggen. Bekende randen en hoeken blijven voorrang houden op het doel. Er is geen volledige kaart van alle muren en grenzen, dus de eerste botsing blijft mogelijk.

### Rode en oranje aanvallen

De bot herkent rode en oranje aanvalsvlakken, ringen bij de voeten en gedeeltelijke rode bogen voor de speler. Bij direct gevaar wijkt hij al uit vóór de tragere tekstherkenning. Hij controleert daarbij ook bekende grenzen. Bij een actieve waarschuwing als `Get away` neemt hij afstand van de vijand, ook zonder rode cirkel. Oude chatregels tellen niet mee. Na de aanval hervat hij hetzelfde gevecht. Water, gebouwen en obstakels blijven voorrang houden.

De bot controleert de groepsmeldingen en het doelportret vóór de volledige schermlezing. Bij een nieuw geselecteerde Longtooth Runner wijkt hij ook bij volle gezondheid direct drie seconden uit. Bij nieuwe treffers verlengt hij de vlucht. Een blijvend portret alleen verlengt de vlucht niet. De precieze afstand tot gewone vijanden is onbekend.

Bij een verlies van minstens 8 procentpunt gezondheid binnen twee seconden vlucht hij minstens vier seconden. Meerdere kleine treffers tellen samen. Onder 88% gezondheid trekt hij zich terug tot minstens 95%. Bij 55% of minder of de melding `refuses to fall` houdt hij minstens zes seconden afstand, ook na een snelle genezing. De bot onderbreekt het zoeken naar kisten en houdt dezelfde elite of baas als doel. In `events.jsonl` staan de meldingen als `escape_warning`, `melee_warning` en `health_warning`.

Bij lage gezondheid kan de bot met ZoneGuide drie keer snel achter elkaar uitwijken. Bij een groepsaanval kan hij na een draai op het vierde beeld meteen door een vrije opening lopen. Blijft de gezondheid dalen tijdens de vlucht, dan kan hij tot vijf snelle stappen zetten. Voor elke volgende snelle stap moet de gezondheidsbalk zichtbaar zijn en moet ZoneGuide een nieuwe meting doorgeven. Na een nederlaag bewaart de bot lokaal maximaal vier beelden van gevaarlijke momenten in de laatste acht seconden als `danger-*.png`.

Bij een groepsmelding zoals `Swarm surrounds you!` of een plotselinge nadering van een baas kan de bot ook met volle gezondheid snel na elkaar uitwijken. Hij vergelijkt de vrije ruimte links, voor en rechts en gebruikt de laatste verplaatsing om terugdraaien te vermijden. Als vijandnamen verborgen zijn, kan duidelijk meer drukte aan één kant de vluchtrichting beïnvloeden. Dit beeldsignaal start op zichzelf geen vlucht. De log vermeldt `swarm` tijdens het uitbreken, `runner` bij een herkend portret, `crowded_side` voor de vermoedelijk drukke kant en `rush` bij een vermoedelijke snelle aanval van een baas.

Bij een groepsaanval blijft vluchten minstens zes seconden belangrijker dan een kist of een terugkeer naar de totems. De bot zoekt ook een doorgang tussen vijanden en een pilaar of muur. Staan er aan beide kanten vijanden, dan geeft hij de voorkeur aan een vrij pad door het midden. Met ZoneGuide onthoudt hij kort de richting op de kaart om rondjes te voorkomen. Hij controleert die richting bij elk beeld opnieuw. In `events.jsonl` toont `wall_side` aan welke kant de bot een obstakel zag. Vergelijk `obstacle_turn` en de volgende posities om te controleren of de draai hielp.

In alle zones controleert de bot ook de vorm van smalle boomstammen en lage kratten. In het logboek staat bij `scenery` de vermoedelijke vorm. Bij een aankondiging van versterkingen wijkt de bot al vier seconden uit. Twee kleinere vijandnamen op verschillende plekken kunnen de groepsvlucht ook starten voordat de Shaman schade oploopt. De herkenning kan obstakels missen als vijanden of spreuken het zicht blokkeren.

Bij een groepsaanval grijpt de bot in na twee draaien op dezelfde plek als hij minstens één keer om een obstakel draaide. Hij houdt zijn doel geselecteerd. Bij het bepalen van de vluchtroute negeert hij een verre tegenstander als deze na twee stappen nog steeds buiten gevechtsafstand zou liggen. Zo blijft de route naar binnen beschikbaar.

Bij snelle schade naast een vijand of tijdens een achtervolging door een Longtooth Runner kan de bot al voor de tweede zichtbare vijandnaam een uitweg kiezen. Na een kaartkeuze controleert hij bij gevaar de gezondheidsbalk, de kijkrichting en de nieuwe meting van ZoneGuide. Zodra het spel hervat kan hij direct verder vluchten. Zo'n snelle stap is te herkennen aan `after_choice` in het logboek.

De herkenning is afgestemd op het zichtbare spelvenster in Arathi Basin. Een andere schermindeling, gevechtseffecten, andere gevels of een uitgang zonder zichtbaar gras kunnen de herkenning verstoren. Met `.venv\Scripts\python.exe -m unittest discover -s tests` kun je de tests uitvoeren zonder het spel te bedienen.

### Teststatus

De tests simuleren voor alle 13 zones de botlus vanaf het startscherm tot de aanroep van de uitrustingscontrole. De optionele tests met `lupa` voeren ook de Lua-code uit met nagebootste spelgegevens en gecomprimeerde schermafbeeldingen. In een live Feralas-run met 90% interfaceschaal werkte de uitlezing. De bot opende een kist en versloeg de eerste baas. De run eindigde na 06:27 in een nederlaag. De daaropvolgende verbeteringen aan navigatie, terugtrekken en totemtelling zijn offline getest.

De Feralas-run van 26 december 2026 eindigde om 03:29 na herhaalde grensmeldingen. Op een opgeslagen beeld las de oude tekstherkenning `u cannat leave the bat` en miste daarmee de waarschuwing. De nieuwe herkenning telt deze afgekorte melding wel. De bot draaide eerder slechts eenmaal kort terug en werd daarna opnieuw naar de rand gestuurd. De langere terugroute en tijdelijke blokkade van kist- en elite-zoekgedrag moeten nog live worden getest.

De volgende Feralas-run eindigde om 05:54. De log toont negen grensmeldingen en acht vastlopers tegen obstakels; beelden tonen een bergwand naast de rand. De nieuwe lokale kaart vermijdt eerder aangetroffen grens- en bergplekken, ook wanneer een baas of kist verderop ligt. Na vastlopen draait de bot verder opzij voordat hij weer vooruit loopt. Dit is met tests gecontroleerd; een nieuwe speelrun moet bevestigen of hij nu wegblijft van die plekken.

De twee Feralas-runs van 24 december 2026 eindigden in een nederlaag. In de tweede koos de bot Healing Wave bij 14 van 15 aanbiedingen, maar op het eindscherm stonden nul geopende caches ondanks 933 Gold en een cacheprijs van 20. De beelden tonen dat hij herhaaldelijk bij een stenen muur terechtkwam. De log bevat 16 grensherstelpogingen en meerdere keren `cache_stuck` direct na een level-up. De wijzigingen hierboven zijn tegen deze gebeurtenissen en met unit-tests gecontroleerd; een nieuwe speelrun is nodig om te zien of hij nu langer overleeft en kisten opent. Een run zonder nederlaag kan de bot nog niet aantonen.

Arathi Basin is de eerste proefzone. Een eerdere run bereikte 16:06 en versloeg vier bazen. De proef met gebouwherkenning op 21 december 2026 eindigde na 10:05 met acht geopende kisten, vijf guardians en twee verslagen bazen. De bot meldde geen binnenruimte, maar kwam in de rivier tussen de rotsen vast te zitten. Na een pauze op 09:29 is de bot bijgewerkt en hervat. De extra waarschuwing via de minimap is pas na afloop toegevoegd. Op het opgeslagen beeld van 07:18 kiest hij nu een bocht weg van de rivier. Dit moet nog in een nieuwe run worden bevestigd.

De volgende poging eindigde na 04:02 door War Stomp. De bot koos tijdens die run onder meer +18% area voor Magma Totem en +15% duration voor Searing Totem. De Armory-controle vond geen upgrades. Er was geen bevestigde waterinloop in die poging, dus het zelfstandig verlaten van de rivier is alleen met opgeslagen beelden en tests gecontroleerd. De voorrang voor Healing Wave op de laatste vrije plek en het filter voor felle gevechtseffecten zijn na afloop toegevoegd.

Een overwinning is nog niet aangetoond. De andere zones vragen afzonderlijke praktijktests. Heroic en de Windows-app zijn voor later. De eerste achtergrondproef in Arathi Basin is na 01:11 afgebroken om een fout in de gezondheidsmeting te herstellen. In de tweede proef liep de spelklok van 02:12 naar 02:18 terwijl Verkenner voor Brave stond. Inmiddels zijn in Feralas volledige achtergrondproeven uitgevoerd, inclusief de uitrustingscontrole.

De tweede achtergrondproef eindigde na 06:58. De Armory-stap vond toen door zachte badge-randen maar zeven van de tien uitgeruste vakken. De detectie is daarna met screenshots uit beide Brave-profielen gecorrigeerd en herkent nu alle tien vakken; een volgende run moet het automatisch equippen opnieuw bevestigen.

De nieuwe focus op één elite is gecontroleerd met opgeslagen beelden van Rumbling Exile en met tests. De nederlaag op 21 december bij 06:28 leidde eerst tot een verkeerde interpretatie van `4/303` onderaan: dat is ervaring, geen HP. De proef op 22 december maakte dat zichtbaar doordat de bot zich bij een volle groene balk telkens terugtrok. De bot leest nu de groene levensbalk naast het portret. De verbeterde keuzes, terugtocht en oranje waarschuwing moeten tijdens een nieuwe live run nog worden bevestigd.

De baasroute is gecontroleerd tegen opgeslagen Arathi-beelden: Kovork wordt om 04:00 herkend en om 04:14 als verslagen bevestigd; Nimar the Slayer wordt om 07:14 herkend en om 07:17 als verslagen bevestigd. De live run die deze beelden leverde, gebruikte nog de vorige botversie en eindigde om 11:29. Bij de uitrustingsstap werd de eerste klik op Main Menu niet gevolgd door een herkend menu. De bot probeert die resultaatknop nu tot drie keer en logt de laatst geziene schermstatus bij een timeout. De nieuwe route, de Lightning Bolt-uitsluiting en deze menustap gelden vanaf de volgende run en moeten daar live worden bevestigd.

In de daaropvolgende Arathi-run verschenen meerdere `BATTLEGROUND CACHE`-schermen wanneer de Shaman over kisten liep. Kovork werd ook verslagen, maar zijn centrale killmelding was door gevechtseffecten onleesbaar en de bot bleef hem zoeken. De aanvullende herkenning van zijn laatste kreet samen met de buitmelding en de Gold/Cache-controle zijn op beelden uit deze run gecontroleerd. De lopende run gebruikt nog de eerder gestarte code; de aanpassingen gelden vanaf de volgende run.
