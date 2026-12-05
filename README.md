# Luxor Estate Dashboard (LED)

[Lees in het Nederlands](README.nl.md)

<img src="assets/hotel-luxor.png" width="104" alt="Hotel Luxor in green pixel art">

A standalone, self-hosted dashboard for an AI estate. This unreleased demo opens on **Reception**, with a failed job, a degraded application and gaps in monitoring above the inventory. It runs entirely from synthetic files.

## Install and start

Use a machine with Python 3.10 or later (standard library) and a browser. Copy this directory to a local folder you own, keeping `src/`, `assets/` and `examples/` together. From the copied directory run

```sh
python3 -B src/serve.py
```

Open [Reception on this machine](http://127.0.0.1:8765/). English is the default. Choose **Nederlands** in the header or visit `/nl`. Only the IPv4 loopback interface is used. If the port is occupied, run `python3 -B src/serve.py --port 0` and open the printed address. Stop with Ctrl+C. Installation needs no package download, build, account or elevated privileges.

## Read the snapshot

The observation clock is fixed at **1 January 2026, 10:02 UTC**. A healthy model runtime and a failed indexing job both have fresh readings. The compute host’s last healthy reading has expired. The lab switch is registered with no reading. Unobserved usage, cost and audit activity are unknown. Jump from an attention item to its inventory entry for the observation time, freshness window and dependencies.

The access and audit section gives the planned read-only scope for Secrets Service, Laddy and Simple A2A Hub. All three are disconnected. The viewer has no provider, discovery, credentials, telemetry or management controls. It keeps no database or mutable operator state. To restore the demo, restore the same source directory with its bundled fixtures.

## Verification and release status

Run `python3 -B -m unittest discover -s tests -v` from the directory above. See [handoff and browser checks](HANDOFF.md) for what has been verified. This is development source. The first alpha still requires independent clean installation, a verified real read-only source and desktop/mobile verification in both languages.

[Observation contract and architecture](docs/ARCHITECTURE.md) · [Example](examples/observation.json) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md) · [MIT license](LICENSE)
