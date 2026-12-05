# Luxor Estate Dashboard (LED)

[Read in English](README.md)

<img src="assets/hotel-luxor.png" width="104" alt="Hotel Luxor in groene pixelstijl">

Een zelfstandig dashboard voor een AI-estate op je eigen machine Deze nog niet uitgebrachte demo opent op **Receptie** Een mislukte taak, een verminderd werkende applicatie en ontbrekende of verouderde metingen staan boven de inventaris Alle gegevens zijn fictief De elders draaiende LED is een afzonderlijke applicatie.

## Installeren en starten

Gebruik een machine met Python 3.10 of hoger (standaardbibliotheek) en een browser Kopieer deze map naar een lokale map waarvan je eigenaar bent Houd `src/`, `assets/` en `examples/` bij elkaar Start vanuit de gekopieerde map met

```sh
python3 -B src/serve.py
```

Open [Receptie op deze machine](http://127.0.0.1:8765/) De standaardtaal is Engels Kies **Nederlands** bovenaan of ga naar `/nl` De server luistert alleen op het IPv4-loopbackadres Is de poort bezet, gebruik dan `python3 -B src/serve.py --port 0` en open het getoonde adres Stop met Ctrl+C De installatie vereist geen pakketdownload, bouwstap, account of beheerdersrechten.

## De momentopname lezen

De vaste peiltijd is **1 januari 2026 om 10.02 UTC** Zowel de gezonde modelruntime als de mislukte indexeringstaak heeft een actuele meting De laatste gezonde meting van de rekenserver is verlopen De labswitch staat in de inventaris zonder meting Ongemeten verbruik, kosten en auditactiviteit zijn onbekend Volg een aandachtspunt naar de inventaris voor de meettijd, de geldigheidsduur en de afhankelijkheden.

Bij toegang en audit staat de geplande leestoegang voor Secrets Service, Laddy en Simple A2A Hub Alle drie zijn niet verbonden De demo heeft geen aanbieders, netwerkverkenning, inloggegevens, telemetrie of beheerknoppen Er is geen database en het dashboard slaat geen wijzigingen op Zet voor herstel dezelfde bronmap met testgegevens terug.

## Verificatie en releasestatus

Voer `python3 -B -m unittest discover -s tests -v` uit vanuit de gekopieerde map Zie de [overdracht en browsercontroles](HANDOFF.md) voor de testresultaten Dit is een ontwikkelversie Voor de eerste alfa zijn onafhankelijke installatie op een schone machine, een geverifieerde echte leesbron en controle op desktop en mobiel in beide talen vereist.

[Meetcontract en architectuur](docs/ARCHITECTURE.nl.md) · [Voorbeeld](examples/observation.json) · [Roadmap](ROADMAP.md) · [Veiligheid](SECURITY.md) · [MIT-licentie](LICENSE)
