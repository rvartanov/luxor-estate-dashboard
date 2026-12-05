# 10 Review record

[Back to the design index](README.md)

## How this design was made

- Written on 5 December 2026 by Claude (Anthropic), on the owner's brief, from: the four repositories as they stood that day; a full reading of the code of Laddy and Secrets Service; an inventory of what the owner's existing dashboard shows and how; the MegaVibe design system; and the interface decisions made in VibeSynergy in the weeks before.
- Evaluated independently the same day by Codex (the Astra model, read-only), asked for a critical review without praise. Its verdict on the first draft: "not ready to freeze. Its strongest security guarantees exceed the mechanisms described."
- This version is the draft after that review. A review is advice; each finding below was weighed and either adopted, adopted in part, or declined with a reason.

## Findings and what was done

| # | Finding | Decision | Where |
|---|---|---|---|
| 1 | The claim that a compromised gateway cannot reach secrets was false: the gateway saw vault bearer tokens and could replay them; workers' copies of grants had no trusted update path | **Adopted.** Secret-bearing traffic no longer passes through the gateway: the vault has its own listener, its own token kind and is the only authority for its grants. Vault tools were removed from MCP. The remaining exposure is stated plainly | [01](01-architecture.md#process-layout), [02](02-identity-access.md#tokens), [05](05-api-mcp.md), [08](08-threat-model.md) |
| 2 | A five-minute confirmation per act class is too broad and does not bind to what is being confirmed | **Adopted.** One passkey signature per act, over a single-use nonce and a digest of the exact act, verified by the worker against a passkey it enrolled itself. The limit of a passkey (it cannot display what is signed) is stated, with the mitigations | [02](02-identity-access.md#fresh-confirmation-for-sensitive-acts) |
| 3 | Authorization rules contradicted each other (action wildcard, Concierge scopes, "nothing runs" versus task creation, a single owner unable to approve) | **Adopted.** One policy table from which checks and tests are generated; no wildcard; drafts defined; approval separated by channel, not by person | [02](02-identity-access.md#policy), [04](04-concierge.md#modes) |
| 4 | Consistency across processes was asserted, not designed | **Adopted.** Durable operation IDs and journals in every worker, "needs reconciliation" as an explicit outcome, revocation by epochs with acknowledgements and fail-closed workers | [01](01-architecture.md#process-layout), [02](02-identity-access.md#tokens) |
| 5 | The broker and collectors lacked destination confinement; the Concierge "never receives a secret" contradicted its provider credentials | **Adopted.** Consumers are bound to an exact entry and destination; a separate `led-egress` worker makes all outbound calls; the concierge process has no network and no keys; adapters have fixed reach | [01](01-architecture.md#process-layout), [03](03-modules.md#using-a-secret-without-seeing-it), [04](04-concierge.md) |
| 6 | Backup, audit and migration promises came too early and lacked protocols | **Adopted.** A snapshot protocol with a shared marker; audit heads checkpointed outside; restore on a clean machine as a gate from phase 1 and before any real secret moves; cut-over and way-back with handling of later writes | [01](01-architecture.md#storage), [07](07-migration-roadmap.md) |
| 7 | Observations could produce false health | **Adopted.** Source authority per resource, receipt time, freshness ceilings, refusal of replayed and future-dated facts, visible disagreement, grouping limited to declared dependencies | [03](03-modules.md#observations) |
| 8 | Release gates contradicted phase contents (heartbeat, rollback, private access before the proxy module) | **Adopted.** A bootstrap ingress in the installer; heartbeat, backup, restore, upgrade and rollback in phase 1; gates written as pass or fail | [01](01-architecture.md#how-led-is-reached), [07](07-migration-roadmap.md#phases-and-gates) |

On the decisions:

| Decision | Reviewer | Result |
|---|---|---|
| D1 front door plus workers | Agree, if workers own enforceable authority | Kept, with findings 1 and 4 |
| D2 SQLite first | Agree; specify contention, full disk, retention; migration is not free | Kept; those points added |
| D3 password plus passkey | Disagree as first written (required versus recommended, recovery undefined) | Passkey required; recovery journey written; per-act confirmation |
| D4 OAuth for cloud clients later | Agree; a public MCP surface needs its own threat model and tool list | Kept; added |
| D9 Concierge autonomy ladder | Disagree: two levels overlapped | Replaced by four modes with defined pause behaviour |

On the interface:

| Point | Decision |
|---|---|
| Five homes, five tabs and a full header strain a 320-pixel Dutch screen | **Adopted**: label length limits, a tested fit, a defined overflow, a slimmer phone header |
| Routes, agents and activity appeared in several homes | **Adopted**: one page per thing, one Activity with filters |
| Remembered tabs and one-open accordions hinder predictable navigation and comparison | **Adopted in part.** Both are VibeSynergy decisions the owner made on purpose, and LED keeps them for the family's sake. Limits added: a direct link always wins, Reception always opens on Now, and comparison views are tables with "open all" |
| Full-screen chat needs back navigation, kept drafts, visible outcomes | **Adopted** |
| Secrets and new tokens need different wording | **Adopted** |
| "One caveat at most" must not apply to safety | **Adopted** |

Missing parts that were added: the [threat model](08-threat-model.md); the supported [resource envelope](01-architecture.md#what-led-needs-to-run); the [lost-device journey, first run and daily-use scenarios](09-journeys.md).

On scope: the reviewer advised proving one useful read-only installation before LED takes on any operational power. **Adopted**: phase 1 is read-only and includes backup, restore, upgrade and rollback; the vault moved behind the complete Estate; the extended artwork set and long history moved later.

## Added after the review

[11 Domains and modules](11-domains.md) was written after the review, on the owner's request for a domain division, full modularity and LED as the base without AI. It changes how the interface is organised, not the security design. [12 Inventory of objects](12-inventory.md) and [13 Signals and notifications](13-signals.md) were added the same evening. On the owner's question the House domain (home automation) and the Memory domain (the personal database) were added to 11 to 13, with a section in the threat model, and [14 Landscape](14-landscape.md) records a survey of existing products. None of the four has been reviewed independently, and the survey rests on public comparison articles and project pages, not on running the products.

## Not yet reviewed

- The revised version itself has not had a second independent pass.
- The palette values and artwork direction have not been seen on real screens.
- Statements about what model providers and MCP clients support are deliberately general. Each is to be verified against official documentation and on the real account at the moment it is built.
