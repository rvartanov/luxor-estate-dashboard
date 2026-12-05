"""Read the bundled synthetic estate. All times belong to its fixed snapshot."""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATEGORY = {
    "model_runtime": "ai", "job": "ai", "application": "services",
    "host": "hardware", "network": "hardware",
}
STATES = ("failed", "degraded", "stale", "unknown", "healthy")


def utc(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo != timezone.utc:
        raise ValueError("Expected UTC")
    return stamp


def valid_record(record, resource, estate, ids, snapshot):
    try:
        ttl = record["fresh_for_seconds"]
        return (
            type(record["schema_version"]) is int and record["schema_version"] == 1
            and record["estate_id"] == estate and record["source"] == "synthetic-adapter"
            and record["resource_id"] == resource["id"] and record["resource_type"] == resource["type"]
            and record["status"] in ("healthy", "degraded", "failed", "unknown")
            and type(ttl) is int and ttl > 0 and utc(record["observed_at"]) <= snapshot
            and all(isinstance(record[k], str) and record[k].strip() for k in ("summary", "summary_nl"))
            and isinstance(record["depends_on"], list) and all(d in ids for d in record["depends_on"])
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def inventory(estate, records):
    snapshot = utc(estate["as_of"])
    ids = {r["id"] for r in estate["resources"]}
    rows = []
    for resource in estate["resources"]:
        matches = [r for r in records if isinstance(r, dict) and r.get("resource_id") == resource["id"]]
        record = matches[0] if len(matches) == 1 else None
        state = "unknown"
        if valid_record(record, resource, estate["estate_id"], ids, snapshot):
            age = (snapshot - utc(record["observed_at"])).total_seconds()
            state = "stale" if age >= record["fresh_for_seconds"] else record["status"]
        else:
            record = None
        rows.append((resource, state, record))
    return rows


def load_demo():
    def read(name):
        return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))
    estate = read("estate.json")
    return estate, inventory(estate, [read("observation.json"), *estate["observations"]])
