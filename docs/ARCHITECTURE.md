# LED architecture

[Nederlands](ARCHITECTURE.nl.md)

## Core and sources
- The core owns a portable register and a unified read model: estates → resources → observations, dependencies, incidents and links. Resources have a stable ID, category, display name, owner and optional parent. Registry entries are not passed arbitrary executable commands.
- A collector supplies a versioned observation from an explicitly configured source. The UI shows source, time and freshness. A missing, unsupported or unauthorized observation is **unknown**; an old observation is **stale**. Neither is healthy, and a missing usage value must not display as zero. Operational health comes from both endpoint checks and job results where available.
- Collect locally or through constrained service APIs; cache observations before rendering. Keep provider tokens and collectors out of the web client. Opt in to hardware, hosted providers, local models, service and node adapters. No broad discovery or network scanning by default.
- Put the inbox of urgent incidents and requested approvals first, with mobile-readable summaries. Distinguish an AI job waiting for a human from an idle or offline runtime. Add measured usage and cost with units and period only when a source supplies them. The estate never has a dependency on one particular AI vendor.

## Integration
- **[Secrets Service](https://github.com/rvartanov/simple-ai-secrets-manager):** manage credentials in the separate service. LED can show integration health and permitted expiry or rotation metadata, not reveal or hold credential values. An adapter gets only its dedicated scoped service identity.
- **[Simple A2A Hub](https://github.com/rvartanov/simple-a2a-hub):** agents, queue health and task status. Creation, dispatch, delegation and approval remain with the Hub; LED does not infer a provider wake capability or show chat contents by default.
- **[Laddy](https://github.com/rvartanov/laddy-the-caddy):** proxy and certificate status plus a link into authenticated management. Changes to live routes or public exposure must be explicitly previewed and approved by the operator at the owning service.
- **Other adapters:** AI providers, local or hosted model runtimes, CI jobs, servers, GPUs, networking, storage, and optional estate services. Adapters start read-only; authentication and a versioned contract are required. No runtime execution of third-party JavaScript or host commands in LED.
- **Bundle:** one install can provision these services together, but does not collapse permissions, storage, tokens or endpoints into one authority. Each service can be upgraded independently. Existing external instances remain valid; bundling is not mandatory.

## Install profiles and data boundary
Independent deployable release, with a fictitious demo and a blank install. The Luxor deployment becomes one private profile, not a hard-coded requirement. Private inventory, logs, exports, prompts, addresses and keys stay outside version control and public output; no telemetry by default. Local test, versioned schema and safe migration from a config copy before connecting real estate data.
