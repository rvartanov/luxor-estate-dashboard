# Changelog / Wijzigingen

## Unreleased / Niet uitgebracht

- Phase 1, piece 2: the policy. A generator turns the action catalogue into a checked-in policy table; one policy function decides every action (allow, allow with passkey, needs approval, draft only, or refuse with a reason in English and Dutch); approvals bind to the digest of the exact act; one registry for action handlers; decisions go to the audit chain; a permission test per action and actor.
- Fase 1, stuk 2: het beleid. Een generator maakt van de handelingencatalogus een vastgelegde beleidstabel; één beleidsfunctie beslist over elke handeling (toestaan, toestaan met passkey, goedkeuring nodig, alleen voorstel, of weigeren met een reden in het Engels en Nederlands); goedkeuringen zijn gebonden aan de digest van precies die handeling; één register voor handelingen; beslissingen gaan naar de auditketen; een rechtentest per handeling en uitvoerder.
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
