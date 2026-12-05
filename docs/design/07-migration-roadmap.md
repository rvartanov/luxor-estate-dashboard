# 07 Migration and roadmap

[Back to the design index](README.md)

## Bringing the four repositories together

- This repository becomes the one place where LED is built. Its name can stay.
- **Laddy** and **Secrets Service**: their domain code is imported with its history (a subtree import), then moved into `led/proxy` and `led/vault`. Their tests come along and must stay green through the move. Their web layers, interfaces and logins are not imported.
- **Simple A2A Hub**: its design documents are folded into this design ([03](03-modules.md#agents-and-hub-working-together), [05](05-api-mcp.md)). No code exists to import.
- Before import, Laddy and Secrets Service each get a license file (decision D7), since neither has one and this repository is MIT.
- The three other repositories stay as they are while LED is being built, and get a short notice at the top of their README that work continues in LED. Existing tags are never changed.
- **Removal (owner's decision, 5 December 2026):** a repository can be removed once its code is merged and LED runs on its own with that tool's functions. Per repository that means, checked and written down:
  1. its code is in this repository with its history (the subtree import), and its tests pass here;
  2. the LED module that replaces it has passed its phase gate, including the adopt and way-back proof;
  3. every estate that ran the standalone tool has moved, and the way-back window has ended;
  4. open issues and anything else that lives only in that repository (release files, discussions) have been moved or deliberately dropped;
  5. links to it from this repository, the design system and other documentation point to LED.
  The Hub repository holds only design documents; it can go as soon as this design is approved and merged, since everything in it is carried over here.
  Removal itself is done only on the owner's explicit go for that repository at that moment, because it cannot be undone.
- LED starts its own version line at `v0.0.1-alpha.1`.

## Moving a running estate into LED

Nothing in a live estate changes because of this design. When the modules exist, each move is a separate, announced step with a way back.

| From | To | How |
|---|---|---|
| A running Secrets Service | LED Vault | A dry run on a copy comes first, including a restore of LED's own backup of it on a clean machine. At cut-over the old service is stopped, its database is copied, and the vault worker adopts the copy (same schema, same key). Existing tokens keep working on the old paths. Way back: within the agreed window, stop the vault worker, export the entries written since cut-over (a tested command), start the old service on the original and import them. After the window the original is archived, not deleted |
| A running Laddy | LED Routes | Dry run on a copy. At cut-over the old service is stopped and the proxy worker adopts a copy of the route state and Caddy data. Routes keep their host names. Way back: stop the proxy worker and start the old unit on the original state; route changes made in between are listed for re-entry |
| A hand-built status dashboard | LED Estate and Reception | An importer reads its service list, check thresholds and open "needs the owner" items into resources, checks and reception items. LED then runs **in shadow** next to the old dashboard until both agree for two weeks. Only then does alerting move |
| A shared folder between two agents | LED Hub | Both agents get tokens and use tasks and threads. The folder stays as fallback until the round trip is proven both ways |

Each importer is tested on synthetic copies in CI. The owner's real configuration never enters the repository.

## Phases and gates

A phase is done when its gate passes, not when its code exists. Every phase ships in English and Dutch, on phone and desktop, with permission tests and failure-state tests for everything that crosses a trust boundary.

| Phase | Delivers | Gate (each line is pass or fail) |
|---|---|---|
| **0 Design** | This design, reviewed; the owner's decisions; the design-system additions agreed | The owner approves. No code before this |
| **1 Foundation, read-only** → `v0.0.1-alpha.1` | Installer with the bootstrap ingress; gateway; sign-in with password and passkey, recovery path; read-scope tokens; policy table and generated tests; audit chain with outside checkpoints; the shell and the `led` palette; Estate register with observations (source authority, receipt time, freshness ceilings) and 14 days of raw history; the push adapter and four collectors (systemd, HTTP, host, result marker); incidents; a fixed-text briefing; read-only API and MCP; the demo estate; `led backup` and `led restore`; upgrade and roll back to the previous version; a simple heartbeat to an outside address | Installs on a clean machine in under 15 minutes by following the guide, without the owner's estate. Restore on a second clean machine reproduces the estate. Upgrade and roll back both work. Unknown, stale and disagreeing sources display correctly. Every row of the policy table has a passing test, refusals included. The five daily-use scenarios of [09](09-journeys.md) pass on a phone at 320 pixels in both languages. Automated accessibility pass is clean. The heartbeat is seen outside, and stopping LED raises the outside alert |
| **2 Estate complete** | The remaining adapters, checks with sustained rules, incident grouping, needs-you with agent API, notifications with quiet hours, time-series roll-ups, the dashboard importer | Shows everything the reference dashboard shows, plus per-item freshness and history. Two weeks of shadow agreement on a real estate, with every difference explained. Grouping tests with independent simultaneous failures pass |
| **3 Vault** | The vault worker with its own listener and Secrets Service's store, vault tokens, passkey confirmation per act, consumers and `led-egress`, vault audit, the adopt importer | All 45 inherited tests pass. The gateway process has no path to a value or a vault token (shown by test and by inspection of the unit's permissions). Operation journal and crash outcomes tested. Adopt, restore and way-back proven on a copy before any real secret moves |
| **4 Concierge, reading** | The concierge process (no network, no keys), provider connections as consumers, the chat panel, Explain mode, the briefing in sentences, budgets, data policy, the reference-model and injection tests | Works with one hosted and one local model. All injection cases fail closed. LED is unchanged with it switched off. Pause stops it within a second |
| **5 Routes** | The proxy worker with Laddy's model, previews per session, public routes with passkey confirmation, history, recovery command, the adopt importer | All 53 inherited tests pass, plus new ones for interrupted applies. LED cannot route to its own internals (tested). Adopt and way-back proven on a copy |
| **6 Agents and Hub** | Agent registry, threads, tasks with leases and outbox, poll and local wake delivery, write tools in MCP, limits, epochs for revocation | Two separately authorised agents exchange an approved task and its result; a third cannot see it. Survives a restart without duplicates. Disabling an agent takes effect in every worker, also one that was down. Replaces one real hand-built agent channel |
| **7 Concierge, steering** | Propose mode with action cards, the operator worker with its allow-list, the autonomous list | Every action goes through the policy table and the audit chain. Autonomous mode is limited to listed low-risk actions with their limits (tested). Pause freezes queued proposals |
| **8 Beta** → `v0.1.0-beta.1` | Operator guides in both languages, known limits written down, the full Dutch translation of the design and guides | Clean install, upgrade, restore and role boundaries proven on a second, independent estate. An independent security review of identity, vault, proxy and Concierge against the [threat model](08-threat-model.md), with findings fixed or accepted in writing |
| Later | OAuth for cloud MCP clients, more people and roles, vendor wake adapters, agent-to-agent federation, signed third-party adapters, `led run` for outside jobs, the full set of figures, PostgreSQL option | Each on its own decision |

Why this order: first prove one useful, read-only LED that installs, restores and upgrades cleanly, and let it run next to the existing dashboard. Only then does LED take on power: first the vault (its code exists, it is the most sensitive part, and provider keys and adapter credentials need it), then the rest. Reading before steering, for people and for the Concierge alike.

## Gates for Memory and House

The domains Memory and House ([11](11-domains.md)) change what LED protects, not only how it is organised. They are not part of phases 1 to 8. Each arrives behind its own gate, in this order at the earliest: House reading after phase 2; Memory reading after phase 3 (it reuses the vault's pattern of a guarding worker); House controls and Memory for agents after phase 7; forgetting together with Memory reading. The gates and what passes them are in [15 Safeguards](15-safeguards.md#12-gates-for-memory-and-house). This section is the one place that says when; other pages point here.

## What must be true before any release is called deployed

- Built from the tested commit, artefact verified.
- The live result checked: sign-in works, each enabled module answers, a known observation arrives, the heartbeat is seen outside.
- The way back (roll back to the previous version, restore from backup) written down and tried for this release. All of this exists from phase 1.
- A public GitHub release makes nothing public on any estate.

## Risks to the plan

| Risk | Answer |
|---|---|
| The scope is large for one product | Modules can be switched off; each phase is useful on its own; the gate, not the calendar, decides |
| The worker split costs more than it protects | It is reviewed at the end of phase 3 with real numbers: units, failure cases, lines of protocol code. The module boundaries stay either way |
| MCP and provider features change quickly | Protocol versions and provider capabilities are tested and recorded per release, never assumed from a name |
| SQLite limits under many agents | Measured in phase 6; the storage layer allows the move |
| The design system lags behind LED's needs | Its additions are part of phase 1, with a tagged release that LED vendors |
| One builder, no second pair of eyes | Every phase gate includes a review by an agent that did not build it; the beta gate includes an independent security review |
