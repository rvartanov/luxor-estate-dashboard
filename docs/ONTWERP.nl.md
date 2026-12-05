# LED-ontwerp: één estate, één voordeur

**Luxor: Estate Dashboard for Humans and AI.** Een ontwerp van MegaVibe. Status: voorstel ter beoordeling, 5 december 2026. Er is nog niets gebouwd.

Dit is de Nederlandse samenvatting. Het volledige ontwerp staat in het Engels in [docs/design](design/README.md); de volledige Nederlandse vertaling volgt zodra het ontwerp is goedgekeurd.

## Wat er verandert

LED was één van vier losse hulpmiddelen. Vanaf nu is LED het ene product waar we op verder bouwen. Laddy (routes), Secrets Service (kluis) en de Hub (samenwerking tussen agents) worden onderdelen van LED. Hun eigen repo's blijven bestaan als geschiedenis.

- Eén aanmelding voor alles, één API met tokens, één MCP-server.
- Een nieuw onderdeel, de **Conciërge**: een AI die het estate in de gaten houdt, uitlegt en helpt sturen, met een chatvenster in LED.
- Eén huisstijl, één navigatie, artwork dat bij elkaar hoort.

## Het product

LED is het huis waar je alles terugvindt, controleert en bestuurt: AI-aanbieders, modellen, agents, hardware, netwerk, diensten, software, domeinen, back-ups, geheimen en routes. Mensen gebruiken de webinterface. Agents gebruiken de API en MCP met een eigen token. De Conciërge kijkt mee. LED maakt samenwerking tussen al die onderdelen mogelijk, makkelijk en veilig.

## De vijf plekken in LED

| Plek | Wat je er vindt |
|---|---|
| **Receptie** | Wat jou nodig heeft: vragen van agents, goedkeuringen, storingen, de dagelijkse briefing |
| **Estate** | Alles wat draait: diensten en apps, hardware, netwerk, back-ups, met status, tijdstip en verloop |
| **Agents** | Je agents, hun taken en gesprekken, modellen en aanbieders, verbruik |
| **Kluis** | Geheimen, wie waarbij mag, en wat er gelezen is |
| **Routes** | Routes, domeinen en certificaten, met voorvertoning en terugdraaien |

De **Conciërge** is op elke pagina te openen.

## De belangrijkste keuzes

1. **Een voordeur met kleine werkers.** De webapplicatie heeft zelf geen kluissleutel en geen systeemrechten, en geheimen lopen er niet doorheen: de kluis heeft een eigen ingang. De kluis, de routes, de metingen, de systeemacties en het verkeer naar buiten draaien elk als een klein, apart onderdeel met alleen de rechten die het nodig heeft. Eén fout in de website, of één misleide AI, kan dan niet bij alle geheimen of een poort open zetten naar internet.
2. **Aanmelden met wachtwoord en passkey.** Voor elke gevoelige handeling (een geheim tonen, een route openbaar maken, toegang wijzigen) bevestig je met je passkey, één bevestiging per handeling. Het onderdeel dat de handeling uitvoert controleert die bevestiging zelf. Kwijtgeraakt toestel: herstel kan alleen met een herstelcode of op de machine zelf.
3. **Tokens met precieze rechten** voor agents, diensten en scripts, met een einddatum en intrekken in één keer. De kluis geeft zijn eigen tokens uit en controleert ze zelf.
4. **Een geheim gebruiken zonder het te zien.** Een agent kan LED vragen een geheim te gebruiken voor een vastgelegde taak, zonder de waarde zelf te krijgen.
5. **Onbekend is niet gezond, ontbrekend is geen nul.** Elk feit heeft een bron en een tijdstip. Oude gegevens worden als verouderd getoond. Een storing verdwijnt nooit uit beeld.
6. **Alles wat iets verandert is een vastgelegde actie**, met voorvertoning, risico-inschatting en waar mogelijk terugdraaien. Er is nergens een vrije opdrachtregel.
7. **De Conciërge werkt via dezelfde ingang als elke andere agent.** Wat hij mag, bepaal jij: uit, uitleggen, voorstellen (jij keurt goed), of een lijst kleine omkeerbare handelingen zelf doen en melden. Bij geheimen, toegang en openbaar maken kan hij nooit. Eén schakelaar zet hem direct stil.
8. **Elke AI-aanbieder, of geen.** Koppelen met een API-sleutel of, waar de aanbieder dat officieel biedt, met OAuth. Een lokaal model is een volwaardige keuze. Budgetten en een beleid voor welke gegevens naar welke aanbieder mogen.
9. **Eén huisstijl.** De navigatie uit VibeSynergy (vijf plekken, op de telefoon een balk onderaan), een nieuw LED-kleurpalet op de bestaande basis, en het hotel als verhaal: Luxor is het hotel, de figuren zijn het personeel.
10. **Kleine database eerst** (SQLite), zodat LED op een schone machine door één persoon te installeren is en een back-up uit een paar bestanden bestaat.

## Volgorde van bouwen

| Fase | Wat |
|---|---|
| 0 | Ontwerp goedgekeurd, jouw beslissingen genomen |
| 1 | Fundament, alleen lezen: installeren, aanmelden, navigatie en huisstijl, het register met metingen, storingen, alleen-lezen API en MCP, een demo-estate, back-up en herstel, upgrade en terugdraaien. Eerste alpha |
| 2 | Estate compleet: alle metingen, meldingen, "heeft jou nodig", twee weken meedraaien naast het huidige dashboard |
| 3 | Kluis |
| 4 | Conciërge die leest en uitlegt, met chatvenster |
| 5 | Routes |
| 6 | Agents en Hub: taken en gesprekken tussen agents |
| 7 | Conciërge die voorstelt en stuurt |
| 8 | Eerste bèta, na installatie, upgrade en herstel op een tweede, onafhankelijk estate |

Een fase is klaar als de toets slaagt, niet als de code er staat.

## Wat jij moet beslissen

Zie de tabel met tien beslissingen in het [ontwerpoverzicht](design/README.md#decisions-that-need-the-owner). Bij elke staat een advies; het ontwerp gaat van dat advies uit tot je anders beslist.

## Onafhankelijke beoordeling

Het eerste concept is dezelfde dag beoordeeld door Codex (model Astra). Het oordeel was: nog niet klaar, de sterkste veiligheidsbeloftes gingen verder dan wat het ontwerp waarmaakte. Alle acht bevindingen zijn verwerkt; wat er met elk punt is gedaan staat in het [reviewverslag](design/10-review.md). Nieuw sindsdien: een [dreigingsmodel](design/08-threat-model.md) dat ook zegt wat LED níet belooft, en [gebruiksscenario's](design/09-journeys.md) waar elke versie aan moet voldoen.
