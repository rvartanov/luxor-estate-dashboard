# Luxor: Estate Dashboard for Humans and AI (LED)

<img src="assets/hotel-luxor.png" width="240" alt="Hotel Luxor in green pixel art, with an orange sign, a robot concierge, a rooftop dish and a check-in terminal">

**The self-hosted house for everything you run: AI providers, models, agents, hardware, services and software.** A MegaVibe project.

LED brings AI services, agents, models, applications and the hardware they rely on into one place. Start with one machine or connect a whole estate, across local and hosted services. Lead with what needs attention, then show what is running, what depends on it and where to manage it.

[Lees in het Nederlands](README.nl.md)

## Product status

Design repository. No installable release or production deployment yet. First planned prerelease: `v0.0.1-alpha.1`, once the foundation phase passes its gate. This repository does not contain any real estate inventory or configuration.

## What LED covers

| Area | What it shows |
|---|---|
| Overview | Incidents, stale observations, blocked jobs and approvals that need attention |
| AI | Providers, local model runtimes, agents, jobs, availability, and usage where reported |
| Services & apps | Health, version, endpoints and dependencies; authenticated links to the product that owns each action |
| Hardware & network | Hosts, accelerators, capacity, storage and network state |
| Access & audit | Integration permissions, recent management actions and secret status without values |

## One product, one front door

Since 5 December 2026 LED is the single product: Laddy the Caddy (routes), Secrets Service (vault) and Simple A2A Hub (agents working together) are LED modules, organised in domains (Infrastructure, AI, Studio, Security and privacy, Knowledge and records, Memory, House, Lounge), with one sign-in, one API with tokens, one MCP server, and a Concierge: an AI that watches the estate and helps steer it. Since 11 December 2026 each module keeps its own repository and joins LED through a module contract (a manifest with name, version, UI, API, health and scopes); this repository holds the portal, the Concierge, the contract and the shared code.

- **[The complete design](docs/design/README.md)** · [Nederlandse samenvatting](docs/ONTWERP.nl.md)
- [Roadmap and gates](ROADMAP.md)
- [Security and reporting](SECURITY.md)
- [Synthetic example observation](examples/observation.json)
- [MIT license](LICENSE)

## Development

LED is managed with [uv](https://docs.astral.sh/uv/). Python 3.11 or later; the code lives in `led/`, the tests in `tests/`.

```sh
uv sync --locked              # install LED and the development tools from uv.lock
uv run pytest                 # the tests
uv run ruff check             # lint
uv run ruff format --check    # formatting
uv run mypy                   # type check (strict for the led package)
uv run led --version
```

CI runs the same checks on every pull request, on x86-64 and arm64 with Python 3.11 and 3.13, plus a check that `uv.lock` is current and a dependency scan with pip-audit. The tests include three that guard the design: a package may import only `led.common` and itself, every text exists in English and Dutch, and no stylesheet or template outside `led/design/` uses a raw colour.

The first standalone install will document prerequisites, configuration, backups and restoration. Do not copy private URLs, credentials, usage exports, model logs or device details into issues or pull requests.
