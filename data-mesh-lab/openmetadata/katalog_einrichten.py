#!/usr/bin/env python3
"""
Richtet den Katalog in OpenMetadata ein ("Katalog als Code").

Das Skript kann beliebig oft ausgefuehrt werden: vorhandene Eintraege werden nur
aktualisiert (PUT = "anlegen oder aktualisieren"). Es braucht nur die Python-
Standardbibliothek und liest alle Passwoerter aus den .env-Dateien der Akteure.

Phase 1: Teams, Klassifikation, Domaenen, Datenbank-Dienste, Ingestion-Pipelines
Phase 2: (sobald die erste Ingestion die Tabellen gefunden hat)
         Datenprodukte mit Asset und Output-Port, Klassifikations-Tag an der Tabelle

Aufruf auf dem Server:  python3 ~/data-mesh-lab/openmetadata/katalog_einrichten.py
"""

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LAB = Path.home() / "data-mesh-lab"
API = "http://localhost:8585/api/v1"
ADMIN = "admin@open-metadata.org"

# Wann der Katalog die Quellen neu einliest (Cron-Syntax, Zeitzone UTC)
ZEITPLAN_METADATEN = "*/30 * * * *"  # Struktur und Beschreibungen: alle 30 Minuten
ZEITPLAN_PROFILER = "*/15 * * * *"   # Zeilenzahl und Statistiken: alle 15 Minuten

KLASSIFIKATION = "Datenklassifikation"
TAGS = {
    "Oeffentlich": "Darf ohne Einschraenkung weitergegeben werden (aggregiert, kein Personenbezug).",
    "Intern": "Nur fuer die Zusammenarbeit der Organisationen der Stadt, nicht fuer die Oeffentlichkeit.",
}

AKTEURE = [
    {
        "ordner": "stadtwerke", "port": 5433, "domaene": "Stadtwerke",
        "domaene_text": "Strom-, Wasser- und Gasversorgung der Musterstadt.",
        "produkt": "stromverbrauch", "produkt_name": "Stromverbrauch",
        "produkt_text": "Stromverbrauch pro Stadtteil, gemessen ueber die Smart Meter der Haushalte und Betriebe.",
        "aktualisierung": "alle 60 Sekunden ein Messwert pro Stadtteil (6 Zeilen)",
        "klasse": "Oeffentlich",
    },
    {
        "ordner": "verkehr", "port": 5434, "domaene": "Verkehr",
        "domaene_text": "Verkehrsplanung und -steuerung der Musterstadt.",
        "produkt": "verkehrszaehlung", "produkt_name": "Verkehrszaehlung",
        "produkt_text": "Anzahl der Fahrzeuge an 8 Zaehlstellen, getrennt nach Pkw, Lkw und Fahrrad, mit Durchschnittsgeschwindigkeit.",
        "aktualisierung": "alle 60 Sekunden ein Zaehlwert pro Zaehlstelle (8 Zeilen)",
        "klasse": "Oeffentlich",
    },
    {
        "ordner": "verwaltung", "port": 5435, "domaene": "Verwaltung",
        "domaene_text": "Stadtverwaltung und Buergerservice der Musterstadt.",
        "produkt": "buergeranfragen", "produkt_name": "Buergeranfragen",
        "produkt_text": "Anfragen und Meldungen der Buergerinnen und Buerger mit Kategorie, Stadtteil und Bearbeitungsstatus, ohne personenbezogene Daten.",
        "aktualisierung": "alle 60 Sekunden 0-5 neue Anfragen; offene Anfragen wechseln waehrend der Dienstzeit ihren Status",
        "klasse": "Intern",
    },
]


# --- Hilfsfunktionen ----------------------------------------------------------
def env_lesen(pfad):
    """Liest eine .env-Datei in ein Woerterbuch (Kommentare werden ignoriert)."""
    werte = {}
    for zeile in Path(pfad).read_text().splitlines():
        if "=" in zeile and not zeile.lstrip().startswith("#"):
            schluessel, wert = zeile.split("=", 1)
            werte[schluessel.strip()] = wert.strip()
    return werte


TOKEN = None


def api(methode, pfad, daten=None, inhalt="application/json", fehler_ok=False):
    """Ruft die REST-API von OpenMetadata auf und gibt die JSON-Antwort zurueck."""
    kopf = {"Content-Type": inhalt}
    if TOKEN:
        kopf["Authorization"] = "Bearer " + TOKEN
    anfrage = urllib.request.Request(
        API + pfad, method=methode, headers=kopf,
        data=json.dumps(daten).encode() if daten is not None else None,
    )
    try:
        with urllib.request.urlopen(anfrage) as antwort:
            text = antwort.read()
            return json.loads(text) if text.strip().startswith(b"{") else {}
    except urllib.error.HTTPError as e:
        if fehler_ok:
            return None
        raise SystemExit(f"FEHLER {e.code} bei {methode} {pfad}: {e.read().decode()[:500]}")


def anmelden():
    global TOKEN
    passwort = env_lesen(LAB / "openmetadata" / ".env")["OM_ADMIN_PASSWORD"]
    antwort = api("POST", "/users/login", {
        "email": ADMIN, "password": base64.b64encode(passwort.encode()).decode(),
    })
    TOKEN = antwort["accessToken"]


def team_ref(name):
    team = api("GET", f"/teams/name/{name}")
    return [{"id": team["id"], "type": "team"}]


# --- Phase 1 ----------------------------------------------------------------------
def phase1():
    api("PUT", "/classifications", {
        "name": KLASSIFIKATION, "mutuallyExclusive": True,
        "description": "Schutzbedarf eines Datenprodukts. Genau eine Stufe pro Datenprodukt.",
    })
    for tag, text in TAGS.items():
        api("PUT", "/tags", {"name": tag, "classification": KLASSIFIKATION, "description": text})
    print(f"Klassifikation {KLASSIFIKATION}: {', '.join(TAGS)}")

    for a in AKTEURE:
        team = f"team_{a['ordner']}"
        api("PUT", "/teams", {
            "name": team, "displayName": f"Team {a['domaene']}", "teamType": "Group",
            "description": f"Verantwortlich fuer die Datenprodukte der Domaene {a['domaene']}.",
        })
        besitzer = team_ref(team)

        api("PUT", "/domains", {
            "name": a["domaene"], "domainType": "Source-aligned",
            "description": a["domaene_text"], "owners": besitzer,
        })

        reader_pw = env_lesen(LAB / a["ordner"] / ".env")["READER_PASSWORD"]
        dienst = api("PUT", "/services/databaseServices", {
            "name": f"{a['ordner']}_postgres",
            "displayName": f"{a['domaene']} - PostgreSQL",
            "serviceType": "Postgres",
            "description": f"Eigene PostgreSQL-Datenbank der Organisation {a['domaene']} (Port {a['port']}).",
            "domains": [a["domaene"]],
            "owners": besitzer,
            "connection": {"config": {
                "type": "Postgres", "scheme": "postgresql+psycopg2",
                "hostPort": f"localhost:{a['port']}", "database": a["ordner"],
                "username": "openmetadata_reader", "authType": {"password": reader_pw},
                "ingestAllDatabases": False,
            }},
        })

        nur_produkte = {"includes": ["^data_products$"]}
        pipelines = [
            (f"{a['ordner']}_metadaten", "metadata", ZEITPLAN_METADATEN, {
                "type": "DatabaseMetadata", "schemaFilterPattern": nur_produkte,
                "includeViews": True, "markDeletedTables": True,
            }),
            (f"{a['ordner']}_profiler", "profiler", ZEITPLAN_PROFILER, {
                "type": "Profiler", "schemaFilterPattern": nur_produkte,
                "computeTableMetrics": True, "computeColumnMetrics": True,
                # echte Zaehlung statt der Schaetzung aus den PostgreSQL-Statistiken
                "useStatistics": False,
            }),
        ]
        for name, typ, zeitplan, quelle in pipelines:
            pipeline = api("PUT", "/services/ingestionPipelines", {
                "name": name, "pipelineType": typ,
                "service": {"id": dienst["id"], "type": "databaseService"},
                "sourceConfig": {"config": quelle},
                "airflowConfig": {"scheduleInterval": zeitplan},
                "loggerLevel": "INFO",
            })
            api("POST", f"/services/ingestionPipelines/deploy/{pipeline['id']}")
            if typ == "metadata" and not tabelle(a, fehler_ok=True):
                api("POST", f"/services/ingestionPipelines/trigger/{pipeline['id']}")
                print(f"  {name}: erste Ausfuehrung gestartet")
        print(f"Domaene {a['domaene']}: Team, Dienst und 2 Pipelines eingerichtet")


# --- Phase 2 ----------------------------------------------------------------------
def tabelle(a, fehler_ok=False):
    fqn = f"{a['ordner']}_postgres.{a['ordner']}.data_products.{a['produkt']}"
    return api("GET", f"/tables/name/{urllib.parse.quote(fqn)}?fields=tags,domains,owners",
               fehler_ok=fehler_ok)


def auf_tabellen_warten(max_sekunden=900):
    start = time.time()
    while time.time() - start < max_sekunden:
        fehlend = [a["produkt"] for a in AKTEURE if not tabelle(a, fehler_ok=True)]
        if not fehlend:
            return
        print(f"  warte auf die Ingestion von: {', '.join(fehlend)}")
        time.sleep(20)
    raise SystemExit("Die Tabellen sind nach 15 Minuten noch nicht im Katalog. Logs der Ingestion pruefen.")


def phase2():
    auf_tabellen_warten()
    for a in AKTEURE:
        t = tabelle(a)
        asset = [{"id": t["id"], "type": "table"}]
        tag_fqn = f"{KLASSIFIKATION}.{a['klasse']}"

        beschreibung = (
            f"{a['produkt_text']}\n\n"
            f"| Eigenschaft | Wert |\n|---|---|\n"
            f"| Owner | Team {a['domaene']} |\n"
            f"| Aktualisierung | {a['aktualisierung']} |\n"
            f"| Klassifikation | {a['klasse']} |\n"
            f"| Schnittstelle | Tabelle `data_products.{a['produkt']}` (PostgreSQL, Port {a['port']}) |\n"
        )
        api("PUT", "/dataProducts", {
            "name": a["produkt"], "displayName": a["produkt_name"],
            "description": beschreibung, "domains": [a["domaene"]],
            "dataProductType": "DATASET",
            "owners": team_ref(f"team_{a['ordner']}"),
            "tags": [{"tagFQN": tag_fqn, "source": "Classification",
                      "labelType": "Manual", "state": "Confirmed"}],
        })
        api("PUT", f"/dataProducts/{a['produkt']}/assets/add", {"assets": asset})
        api("PUT", f"/dataProducts/{a['produkt']}/outputPorts/add", {"assets": asset})

        if tag_fqn not in [x["tagFQN"] for x in t.get("tags", [])]:
            api("PATCH", f"/tables/{t['id']}", [{
                "op": "add", "path": "/tags/-",
                "value": {"tagFQN": tag_fqn, "source": "Classification",
                          "labelType": "Manual", "state": "Confirmed"},
            }], inhalt="application/json-patch+json")

        # Owner wird vom Dienst nicht an die Tabelle vererbt: direkt setzen
        if not t.get("owners"):
            api("PATCH", f"/tables/{t['id']}", [{
                "op": "add", "path": "/owners", "value": team_ref(f"team_{a['ordner']}"),
            }], inhalt="application/json-patch+json")
        print(f"Datenprodukt {a['produkt']}: Domaene {a['domaene']}, Output-Port gesetzt, Tag {tag_fqn}")


if __name__ == "__main__":
    anmelden()
    phase1()
    phase2()
    print("Katalog eingerichtet.")
