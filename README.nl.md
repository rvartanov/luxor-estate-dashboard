# Luxor: Estate Dashboard for Humans and AI (LED)

<img src="assets/hotel-luxor.png" width="240" alt="Hotel Luxor in groene pixelstijl, met een oranje bord, een robotconciërge, een dakschotel en een incheckterminal">

**Een dashboard op je eigen infrastructuur voor het beheer van een AI-estate.** Een MegaVibe-project.

LED brengt AI-diensten, agents, modellen, applicaties en de hardware waarop ze draaien bij elkaar. Begin met één machine of sluit een heel estate aan, lokaal en bij externe aanbieders. Zie eerst wat aandacht vraagt, daarna wat er draait, waarvan het afhankelijk is en waar je het beheert.

[English](README.md)

## Eén product, één voordeur

Sinds 5 december 2026 is LED het ene product: Laddy the Caddy (routes), Secrets Service (kluis) en Simple A2A Hub (samenwerking tussen agents) gaan verder als onderdelen van LED, met één aanmelding, één API met tokens, één MCP-server en een Conciërge: een AI die het estate in de gaten houdt en helpt sturen. Hun eigen repo's blijven tot LED hun functies heeft overgenomen.

**[Het ontwerp in het kort (Nederlands)](docs/ONTWERP.nl.md)** · [Volledig ontwerp (Engels)](docs/design/README.md)

## Productstatus

Ontwerprepo, nog geen installatiepakket of productie-uitrol. De eerste geplande prerelease is `v0.0.1-alpha.1`, zodra de zelfstandige alleen-lezen MVP te installeren en getest is. Deze repo bevat geen echte inventaris of configuratie van een estate.

## Wat je ziet

| Rubriek | Inhoud |
|---|---|
| Overzicht | Incidenten, verouderde metingen, vastgelopen taken en open goedkeuringen |
| AI | Aanbieders, lokale modelruntimes, agents, taken, beschikbaarheid en gemeten verbruik |
| Diensten en apps | Status, versie, toegang en afhankelijkheden, met links naar het juiste beheerscherm |
| Hardware en netwerk | Hosts, accelerators, capaciteit, opslag en netwerkstatus |
| Toegang en audit | Rechten van koppelingen, beheerhandelingen en status van geheimen zonder waarden |

## Los koppelen of als één pakket installeren

Koppel bestaande diensten met alleen-lezen adapters. Of installeer één pakket waarin LED, Secrets Service, Laddy en Simple A2A Hub samen worden ingericht. In beide vormen gelden dezelfde adapters en veiligheidsgrenzen. Koppelingen staan standaard uit en voeren geen willekeurige scripts uit.

- [Architectuur en koppelingen](docs/ARCHITECTURE.nl.md) · [EN](docs/ARCHITECTURE.md)
- [Roadmap en acceptatiechecks (EN/NL)](ROADMAP.md)
- [Veiligheid en melden (EN/NL)](SECURITY.md)
- [Fictieve voorbeeldmeting](examples/observation.json)
- [MIT-licentie](LICENSE)

De eerste zelfstandige installatie beschrijft vereisten, configuratie, back-up en herstel. Plaats geen privé-URL's, geheimen, verbruiksexports, modellogs of apparaatgegevens in issues of pull requests.
