"""Server-rendered bilingual Reception, with standard links throughout."""
from html import escape

from model import CATEGORY, STATES


def page(lang, estate, rows):
    def t(en, nl):
        return nl if lang == "nl" else en

    labels = dict(failed=t("Failed", "Mislukt"), degraded=t("Degraded", "Verminderd"),
                  stale=t("Stale", "Verouderd"), unknown=t("Unknown", "Onbekend"),
                  healthy=t("Healthy", "Gezond"))
    categories = {"ai": "AI", "services": t("Services &amp; apps", "Diensten en apps"),
                  "hardware": t("Hardware &amp; network", "Hardware en netwerk")}
    types = dict(model_runtime=t("Model runtime", "Modelruntime"), job=t("Job", "Taak"),
                 application=t("Application", "Applicatie"), host=t("Host", "Server"),
                 network=t("Network device", "Netwerkapparaat"))
    names = {r["id"]: escape(r["name"][lang]) for r, _, _ in rows}
    reception = t("Reception", "Receptie")
    inventory = t("Inventory", "Inventaris")
    attention = t("Needs attention", "Vraagt aandacht")
    access = t("Access &amp; audit", "Toegang en audit")
    missing = t("No usable observation.", "Geen bruikbare meting.")
    source = t("Source", "Bron")
    fixture = t("Built-in fixture", "Ingebouwde testgegevens")

    def stamp(value):
        return f'<time datetime="{escape(value)}">{escape(value.replace("T", " ").replace("Z", " UTC"))}</time>'

    def badge(state):
        return f'<span class="badge {state}">{labels[state]}</span>'

    def detail(state, record):
        if record is None:
            return missing
        summary = escape(record["summary_nl" if lang == "nl" else "summary"])
        if state == "stale":
            return t("Last reported", "Laatst gemeld") + f' ({labels[record["status"]]}). {summary}'
        return summary

    priorities = {
        "failed": t("High priority", "Hoge prioriteit"),
        "degraded": t("Medium priority", "Gemiddelde prioriteit"),
        "stale": t("Review freshness", "Controleer actualiteit"),
        "unknown": t("Review coverage", "Controleer meetdekking"),
    }
    items = []
    for r, state, record in sorted(rows, key=lambda row: STATES.index(row[1])):
        if state != "healthy":
            items.append(f'<li>{badge(state)}<div><a href="#{escape(r["id"])}">{names[r["id"]]}</a>'
                         f'<p>{detail(state, record)}</p><small>{priorities[state]}</small></div></li>')

    groups = []
    for key, title in categories.items():
        cards = []
        for r, state, rec in rows:
            if CATEGORY[r["type"]] != key:
                continue
            meta = t("Observation time unknown", "Meettijd onbekend")
            deps = ""
            if rec:
                fresh = t("Expired", "Verlopen") if state == "stale" else t("Fresh", "Actueel")
                meta = (f'{stamp(rec["observed_at"])} · {fresh} '
                        f'({t("window", "termijn")} {rec["fresh_for_seconds"]} s)')
                if rec["depends_on"]:
                    deps = '<p>' + t("Depends on", "Afhankelijk van") + ' · ' + ", ".join(
                        f'<a href="#{escape(d)}">{names[d]}</a>' for d in rec["depends_on"]) + '</p>'
            cards.append(f'<article tabindex="-1" id="{escape(r["id"])}"><small>{types[r["type"]]}</small>'
                         f'<h4>{names[r["id"]]}</h4>{badge(state)}<p>{detail(state, rec)}</p>'
                         f'<p class="meta">{meta}</p>{deps}</article>')
        groups.append(f'<section><h3>{title}</h3><div class="cards">{"".join(cards)}</div></section>')

    planned = [
        ("Secrets Service", t("Health and permitted expiry or rotation metadata.", "Status en toegestane gegevens over verloop of rotatie.")),
        ("Laddy", t("Proxy and certificate status.", "Proxy- en certificaatstatus.")),
        ("Simple A2A Hub", t("Agent, queue and task status.", "Agent-, wachtrij- en taakstatus.")),
    ]
    integrations = "".join(f'<li><div><strong>{name}</strong><p>{scope}</p></div>'
                           f'<span>{t("Not connected", "Niet verbonden")}</span></li>' for name, scope in planned)
    language = "English" if lang == "nl" else "Nederlands"
    other = "en" if lang == "nl" else "nl"
    return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{reception} · Luxor Estate Dashboard</title><link rel="stylesheet" href="/style.css"></head>
<body><a class="skip" href="#main">{t("Skip to overview","Naar het overzicht")}</a>
<header><div class="bar"><strong>Luxor Estate Dashboard</strong><a lang="{other}" hreflang="{other}" href="/{other}">{language}</a></div></header>
<main id="main" tabindex="-1"><div class="intro"><div><p class="eyebrow">{t("Synthetic estate","Fictieve estate")} / demo-estate</p>
<h1>{reception}</h1><p>{t("Read-only snapshot as of","Alleen-lezen momentopname van")} {stamp(estate["as_of"])}.</p>
<p>{source} · {fixture} (synthetic-adapter)</p></div><img src="/hotel-luxor.png" width="104" height="104" alt="Hotel Luxor"></div>
<nav aria-label="{t("Sections","Onderdelen")}"><a href="#attention">{attention}</a><a href="#inventory">{inventory}</a><a href="#access">{access}</a></nav>
<section id="attention"><h2>{attention}</h2><ul class="attention">{"".join(items)}</ul></section>
<section id="inventory"><h2>{inventory}</h2><p>{t("Freshness is measured at the snapshot time. Unobserved usage and cost are unknown and never counted as zero.",
"De meettijd wordt vergeleken met de tijd van de momentopname. Ongemeten verbruik en kosten zijn onbekend en tellen nooit als nul.")}</p>
{"".join(groups)}</section><section id="access"><h2>{access}</h2>
<p>{t("This demo reads bundled fixtures. It has no credentials, management actions or connected audit source. Audit activity is unknown.",
"Deze demo leest meegeleverde testgegevens. Er zijn geen inloggegevens, beheeracties of aangesloten auditbronnen. Auditactiviteit is onbekend.")}</p>
<h3>{t("Optional integrations","Optionele koppelingen")}</h3><p>{t("Planned read-only scope","Geplande leestoegang")}</p>
<ul class="integrations">{integrations}</ul></section></main></body></html>"""
