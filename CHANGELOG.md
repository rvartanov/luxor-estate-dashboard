# Changelog / Wijzigingen

## Unreleased / Niet uitgebracht

- Phase 1, piece 2: the policy. A generator turns the action catalogue into a checked-in policy table; one policy function decides every action (allow, allow with passkey, needs approval, draft only, or refuse with a reason in English and Dutch); approvals bind to the digest of the exact act; one registry for action handlers; decisions go to the audit chain; a permission test per action and actor.
- Fase 1, stuk 2: het beleid. Een generator maakt van de handelingencatalogus een vastgelegde beleidstabel; één beleidsfunctie beslist over elke handeling (toestaan, toestaan met passkey, goedkeuring nodig, alleen voorstel, of weigeren met een reden in het Engels en Nederlands); goedkeuringen zijn gebonden aan de digest van precies die handeling; één register voor handelingen; beslissingen gaan naar de auditketen; een rechtentest per handeling en uitvoerder.
- Security review of the policy, all findings fixed: approvals are given only by the owner in a browser with a passkey, never by the requester, and work once (a ledger of used approvals); derived classes come from trusted facts, never from the request; a hidden Memory space reads as absent to every non-member; scope placeholders bind to the act and wildcards are refused; a medium act by a token or the Concierge needs approval except on one listed row; handlers run only with a ticket from the policy; the audit log hashes the target of a `not_found` refusal; an independent test compares the catalogue with the table.
- Beveiligingsbeoordeling van het beleid, alle bevindingen verholpen: goedkeuringen geeft alleen de eigenaar in een browser met een passkey, nooit de aanvrager, en ze werken één keer (een register van gebruikte goedkeuringen); afgeleide klassen komen uit vertrouwde feiten, nooit uit het verzoek; een verborgen Geheugenruimte bestaat niet voor wie er geen lid van is; plaatshouders in scopes zijn gebonden aan de handeling en jokertekens worden geweigerd; een middelzware handeling door een token of de Conciërge vraagt goedkeuring, behalve op één genoemde regel; handelingen draaien alleen met een bewijs van het beleid; het auditlogboek hasht het doel van een weigering `not_found`; een onafhankelijke test vergelijkt de catalogus met de tabel.
- Fixed a race in storage: several processes opening a new database at once could fail with "database is locked" while switching to write-ahead logging; that switch and the start of a write transaction are now retried for a bounded time.
- Race in de opslag verholpen: meerdere processen die tegelijk een nieuwe database openden konden falen met "database is locked" bij het overschakelen op write-ahead logging; die overschakeling en het begin van een schrijftransactie worden nu een begrensde tijd opnieuw geprobeerd.

- Phase 1, piece 1: the package layout, the `led` command (`--version`, `audit verify`), CI on x86-64 and arm64, and the shared foundation: storage with migrations and the backup marker, the audit chain, the internal protocol with operation journal, and English and Dutch texts.
- Fase 1, stuk 1: de pakketindeling, het commando `led` (`--version`, `audit verify`), CI op x86-64 en arm64, en de gedeelde basis: opslag met migraties en de back-upmarkering, de auditketen, het interne protocol met operatiejournaal, en teksten in het Engels en Nederlands.

- Added the phase 1 plan: twelve pieces, their order and what each must prove. Choosing what the phone shows moves to phase 1 with the first channel, Web Push.
- Plan voor fase 1 toegevoegd: twaalf stukken, hun volgorde en wat elk moet bewijzen. Kiezen wat de telefoon laat zien komt in fase 1, samen met het eerste kanaal, Web Push.

- Second independent review of the domain, inventory, signal and landscape pages; all fifteen findings adopted in a new Safeguards page.
- Tweede onafhankelijke beoordeling van de pagina's over domeinen, inventaris, signalen en landschap; alle vijftien bevindingen verwerkt in een nieuwe pagina Waarborgen.

- Added the Memory domain (the personal database of the owners).
- Het domein Geheugen (de persoonlijke database van de eigenaren) toegevoegd.

- Added the House domain (home automation) and a survey of existing products with what LED learns from them.
- Het domein Huis (domotica) toegevoegd, en een overzicht van bestaande producten met wat LED ervan leert.

- Defined a standalone LED product, adapter boundaries and optional installation bundle.
- Zelfstandig LED-product beschreven, inclusief grenzen voor koppelingen en de optionele installatiebundel.

- Added the Hotel Luxor mascot to both READMEs.
- De mascotte Hotel Luxor toegevoegd aan beide README-bestanden.

- Rewrote the design: LED becomes the single product with Routes, Vault, Agents and Hub as modules, one sign-in, one API and MCP server, and the Concierge.
- Ontwerp herschreven: LED wordt het ene product met Routes, Kluis, Agents en Hub als onderdelen, één aanmelding, één API en MCP-server, en de Conciërge.
