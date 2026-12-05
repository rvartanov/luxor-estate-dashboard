# LED-architectuur

[English](ARCHITECTURE.md)

## Kern en bronnen
- LED beheert een overdraagbaar register en leesmodel: estates → onderdelen → metingen, afhankelijkheden, incidenten en links. Een onderdeel heeft een stabiel ID, categorie, zichtbare naam, eigenaar en eventueel een bovenliggend onderdeel. Registeritems bevatten geen uitvoerbare opdrachten.
- Verzamelaars leveren meetgegevens met een schemaversie uit expliciet gekozen bronnen. LED toont herkomst, meettijd en actualiteit. Ontbrekend, niet ondersteund of niet toegankelijk is **onbekend**, een oude meting is **verouderd**. Geen van beide is groen; ontbrekend verbruik is niet nul. Toon het resultaat van taken naast de bereikbaarheid van de dienst.
- Verzamel lokaal of via een beperkte API en sla metingen op vóór de pagina ze ophaalt. De webbrowser ziet geen broncredentials. Koppel hardware, lokale modellen, cloudaanbieders en diensten alleen na inschakelen; geen brede ontdekking of netwerkscan standaard.
- Het overzicht begint bij incidenten en open goedkeuringen en is ook op een telefoon leesbaar. Maak onderscheid tussen een taak die op de gebruiker wacht en een modelruntime die niets doet. Toon verbruik en kosten met eenheid en periode, en alleen als de bron meetdata levert. LED is niet afhankelijk van één AI-leverancier.

## Koppelingen
- **[Secrets Service](https://github.com/rvartanov/simple-ai-secrets-manager):** beheert de geheimen zelf. LED kan dienststatus en toegestane verloop- of rotatiemetadata tonen, nooit waarden. Elke adapter krijgt een eigen beperkte identiteit.
- **[Simple A2A Hub](https://github.com/rvartanov/simple-a2a-hub):** agent-, wachtrij- en taakstatus. De Hub blijft eigenaar van opdrachten, activering en goedkeuringen. LED verzint geen ondersteunde activatie en toont standaard geen gespreksteksten.
- **[Laddy](https://github.com/rvartanov/laddy-the-caddy):** proxy- en certificaatstatus en een link naar het afgeschermde beheer. Wijzigingen aan live routes en publieke bereikbaarheid vereisen een voorbeeld en expliciete goedkeuring in de beherende dienst.
- **Andere adapters:** AI-aanbieders, lokale of externe modelsystemen, CI, hosts, GPU's, netwerk, opslag en optionele estate-diensten. Begin alleen-lezen en gebruik een versiecontract en afzonderlijke authenticatie. Geen externe JavaScript-plug-ins of willekeurige hostopdrachten in LED.
- **Bundel:** één installatie kan deze diensten samen inrichten, maar voegt rechten, opslag, toegangen of endpoints niet samen. Elke dienst blijft apart te upgraden en bestaande instanties blijven bruikbaar.

## Installatie en datagrens
Een zelfstandige release met een fictieve demo en een lege installatie. Luxor is één privéprofiel, geen vereiste. Echte inventaris, adressen, sleutels, logs en prompts blijven uit Git en publieke uitvoer; geen telemetrie standaard. Test lokaal met een configuratiekopie vóór je echte estate verbindt.

## Geïmplementeerd meetcontract (v1)

De enige adapter leest bij het starten twee vaste UTF-8-JSON-bestanden. Het register en de peiltijd staan in `examples/estate.json`. De metingen daarin en de losse meting in `examples/observation.json` gebruiken hetzelfde formaat. Elk onderdeel heeft een stabiel ID, type en naam in beide talen. Het type bepaalt de categorie. Alle metingen horen bij dezelfde momentopname en blijven in geheugen.

| Meetveld | Betekenis in deze demo |
|---|---|
| schema_version | Geheel getal 1 |
| estate_id, resource_id, resource_type | Komen overeen met het geregistreerde estate en onderdeel |
| source | Vaste bronnaam synthetic-adapter |
| observed_at, fresh_for_seconds | UTC-meettijd en positieve gehele geldigheidsduur in seconden |
| status | healthy, degraded, failed of unknown |
| summary, summary_nl | Gewone Engelse en Nederlandse tekst, met HTML-tekens veilig weergegeven |
| depends_on | Lijst met ID’s uit hetzelfde register |

De leeftijd is de peiltijd min de meettijd. Zodra de geldigheidsduur is bereikt, wordt de status verouderd en is het laatste resultaat herkenbaar als historisch. Ontbrekende, dubbele, niet-ondersteunde, toekomstige of ongeldige metingen geven de status onbekend. Er worden geen verbruikswaarden afgeleid. De hierboven beschreven koppelingen zijn toekomstplannen. De server biedt via vaste leesroutes twee taalweergaven, een stijlblad en een afbeelding aan.
