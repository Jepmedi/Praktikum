# Data-Mesh-Lab: verteilte Datenprodukte mit OpenMetadata

**Aufgabe:** Eine verteilte Struktur aufbauen, in der Datenprodukte periodisch befüllt und mit OpenMetadata „veröffentlicht“ werden.

Drei unabhängige Organisationen der fiktiven Stadt „Musterstadt“ betreiben jeweils ihre **eigene Datenbank** mit einem **eigenen Datenprodukt**, das ein Skript jede Minute befüllt. Ein **zentraler Katalog** (OpenMetadata) liest die Datenprodukte regelmäßig ein und macht sie mit Domäne, Owner, Beschreibung, Klassifikation und Statistiken auffindbar. Szenario und Datenmodell: [SZENARIO.md](SZENARIO.md).

## Architektur

```
 Stadtwerke (Domäne)          Verkehr (Domäne)             Verwaltung (Domäne)
 ┌───────────────────────┐    ┌───────────────────────┐    ┌───────────────────────┐
 │ producer.py  (60 s)   │    │ producer.py  (60 s)   │    │ producer.py  (60 s)   │
 │      │ INSERT         │    │      │ INSERT         │    │      │ INSERT/UPDATE  │
 │      ▼                │    │      ▼                │    │      ▼                │
 │ PostgreSQL :5433      │    │ PostgreSQL :5434      │    │ PostgreSQL :5435      │
 │ data_products.        │    │ data_products.        │    │ data_products.        │
 │   stromverbrauch      │    │   verkehrszaehlung    │    │   buergeranfragen     │
 └──────────▲────────────┘    └──────────▲────────────┘    └──────────▲────────────┘
            │ nur Lesen (openmetadata_reader)                         │
            └───────────────────────┬────────────────────────────────┘
                     ┌──────────────┴───────────────────────────┐
                     │ OpenMetadata 2.1.2 (zentraler Katalog)   │
                     │  Ingestion (Airflow): Metadaten alle 30  │
                     │  Minuten, Profiler alle 15 Minuten       │
                     │  Server :8585, eigene PostgreSQL,        │
                     │  Elasticsearch                           │
                     └──────────────────────────────────────────┘
```

Jeder Akteur ist ein **eigenes Docker-Compose-Projekt** (eigener Ordner, eigene Datenbank, eigene Passwörter). So wird simuliert, dass die Organisationen ihre Infrastruktur selbst betreiben (*Domain Ownership*).

| Ordner | Inhalt |
|---|---|
| `stadtwerke/`, `verkehr/`, `verwaltung/` | `docker-compose.yml` (PostgreSQL + Producer), `init.sql` (Schema, Tabelle, Regeln, Benutzer), `producer.py` (Simulation), `Dockerfile` |
| `openmetadata/` | `docker-compose.official.yml` (Originaldatei von OpenMetadata), `anpassen.py` (erzeugt daraus `docker-compose.yml` für den THM-Server), `init/zz-passwoerter.sql`, `katalog_einrichten.py` (Katalog als Code) |

## Umsetzung der Data-Mesh-Prinzipien

| Prinzip | Umsetzung im Lab |
|---|---|
| **Domain Ownership** | drei getrennte Projekte; jede Domäne hat ein Team als Owner (`team_stadtwerke`, …) |
| **Data as a Product** | Tabellen im Schema `data_products`; Beschreibung direkt in der Datenbank (`COMMENT ON`), von OpenMetadata übernommen; in OpenMetadata je ein *Data Product* mit Steckbrief, Owner, Klassifikation und Output-Port |
| **Self-Service-Plattform** | alle Akteure nach demselben Muster (gleicher Aufbau, gleiches Dockerfile); der Katalog wird per Skript eingerichtet |
| **Federated Computational Governance** | Regeln als Code in der Datenbank jeder Domäne (siehe unten) und eine gemeinsame Klassifikation `Datenklassifikation` (`Oeffentlich`, `Intern`) im Katalog |

### Regeln als Code (Auszug)

| Regel | Technik |
|---|---|
| nur gültige Stadtteile (gemeinsamer Schlüssel aller Domänen) | `CHECK (stadtteil IN (...))` in allen drei Tabellen |
| keine negativen Mengen, Geschwindigkeit 0–130 km/h | `CHECK` |
| keine Duplikate pro Zeitpunkt | Primärschlüssel `(messzeitpunkt, stadtteil)` bzw. `(messzeitpunkt, zaehlstelle_id)` |
| Status nur `offen` → `in_bearbeitung` → `erledigt` | Trigger `pruefe_statuswechsel()` |
| `erledigt_am` genau dann gesetzt, wenn erledigt | `CHECK` über zwei Spalten |
| keine personenbezogenen Daten in `buergeranfragen` | Spalten für Name/Adresse/Kontakt existieren nicht (*Privacy by Design*) |
| Katalog darf nur lesen | Benutzer `openmetadata_reader`: nur `SELECT` |
| Producer darf nur einfügen | Benutzer `<domäne>_producer`: `SELECT` + `INSERT`, Verwaltung zusätzlich `UPDATE` nur auf `status` und `erledigt_am` |

## Ergebnis im Katalog

- 3 Domänen (`Source-aligned`) mit Team als Owner
- 3 Datenbank-Dienste, je 2 geplante Pipelines (Metadaten, Profiler), alle erfolgreich
- 3 Tabellen mit Beschreibung, allen Spaltenbeschreibungen, Domäne, Owner und Klassifikations-Tag
- 3 Datenprodukte mit Tabelle als Asset und **Output-Port**
- Suche: „Stadtteil“ findet alle drei Datenprodukte (gemeinsamer Schlüssel), „Fahrrad“ nur `verkehrszaehlung`
- Der Profiler zeigt die wachsende Zeilenzahl über die Zeit (Aktualisierung sichtbar)

### Screenshots aus OpenMetadata

**Datenbank-Dienst der Domäne Verkehr:** Domäne `Verkehr`, Owner `Team Verkehr`, gefundene Assets (1 Datenbank, 1 Schema, 1 Tabelle, 7 Spalten) und Abdeckung der Metadaten.

![Dienst Verkehr](screenshots/01-dienst-verkehr.png)

**Datenprodukt `stromverbrauch` der Stadtwerke:** Tabellen- und Spaltenbeschreibungen kommen direkt aus der Datenbank (`COMMENT ON`), Pipeline „Sain“ (zuletzt vor 9 Minuten gelaufen), zugeordnetes Datenprodukt `Stromverbrauch` und Klassifikation `Oeffentlich`.

![Tabelle stromverbrauch](screenshots/02-tabelle-stromverbrauch.png)

**Datenprodukt `verkehrszaehlung`:** 7 dokumentierte Spalten; Schlüsselsymbol = Primärschlüssel `(messzeitpunkt, zaehlstelle_id)`.

![Tabelle verkehrszaehlung](screenshots/03-tabelle-verkehrszaehlung.png)

**Spaltenprofil `durchschnitt_kmh`:** Der Profiler berechnet Kennzahlen pro Spalte. Die **Nullität von 7 %** ist gewollt: Wenn in einer Minute kein Kfz gezählt wird, bleibt die Geschwindigkeit leer statt 0 (eine 0 würde Stau bedeuten). Der Katalog macht diese Qualitätseigenschaft sichtbar.

![Spaltenprofil durchschnitt_kmh](screenshots/04-spaltenprofil-durchschnitt-kmh.png)

**Domänenfilter:** Oben rechts ist die Domäne `Verkehr` gewählt. Das Schema der Stadtwerke zeigt deshalb „0 Tableaux“: Die Tabelle ist nicht weg, sondern gehört zur Domäne `Stadtwerke` und wird ausgeblendet. So sieht ein Team nur die Datenprodukte seiner eigenen Domäne.

![Domänenfilter](screenshots/05-domaenenfilter.png)

> Hinweis: Die Kennzahlen pro Spalte liest die Oberfläche aus dem Suchindex. OpenMetadata baut ihn standardmäßig nur einmal pro Woche neu auf (Anwendung *Search Indexing*, sonntags 00:30); nach dem ersten Profiler-Lauf muss er einmal neu aufgebaut werden (Einstellungen → Anwendungen → Search Indexing → Ausführen).

## Betrieb auf dem THM-Server

**Starten** (jeweils im Ordner; die Akteure zuerst, dann der Katalog):
```bash
cd ~/data-mesh-lab/stadtwerke   && docker compose up -d --build
cd ~/data-mesh-lab/verkehr      && docker compose up -d --build
cd ~/data-mesh-lab/verwaltung   && docker compose up -d --build
cd ~/data-mesh-lab/openmetadata && python3 anpassen.py docker-compose.official.yml docker-compose.yml && docker compose up -d
python3 ~/data-mesh-lab/openmetadata/katalog_einrichten.py
```
Jeder Ordner braucht eine `.env` mit den Passwörtern (nicht im Git), z. B. für einen Akteur:
```
POSTGRES_PASSWORD=...
READER_PASSWORD=...
PRODUCER_PASSWORD=...
```
und für OpenMetadata `DB_HOST`, `ELASTICSEARCH_HOST`, `AIRFLOW_DB_HOST` (= `localhost`), `PIPELINE_SERVICE_CLIENT_ENDPOINT=http://localhost:8080`, `SERVER_HOST_API_URL=http://localhost:8585/api` sowie `OM_POSTGRES_PASSWORD`, `DB_USER_PASSWORD`, `AIRFLOW_DB_PASSWORD`, `AIRFLOW_PASSWORD`, `OM_ADMIN_PASSWORD`.

**Weboberfläche** (über VPN der THM): Tunnel vom eigenen PC, dann `http://localhost:8585` öffnen, Login `admin@open-metadata.org`:
```bash
ssh -N -L 8585:localhost:8585 Praxisphase
```

## Automatischer Test

`pruefen.sh` prüft den ganzen Lab in einem Durchlauf, ohne Daten zu verändern (verbotene Befehle laufen mit `WHERE false` oder werden mit `ROLLBACK` zurückgenommen):

```bash
bash ~/data-mesh-lab/pruefen.sh
```

| Bereich | Prüfungen |
|---|---|
| je Akteur | Datenbank *healthy*, Producer läuft und hat in den letzten 3 Minuten geschrieben, Lese-Benutzer liest mit Passwort, Lese-Benutzer und Producer dürfen nicht löschen, falsches Passwort und unbekannter Stadtteil werden abgelehnt |
| Verwaltung | unerlaubte Statuswechsel (Trigger), `erledigt` ohne Datum, Producer darf die Kategorie nicht ändern |
| Katalog | Server antwortet, alle 6 Pipelines geplant und erfolgreich, Tabellen vollständig dokumentiert, Domäne/Owner/Datenprodukt/Klassifikation gesetzt, Output-Port, Profil aktuell (Zeilenzahl höchstens 5 % neben der Datenbank, jünger als 30 min), Suche nach „Stadtteil“ findet alle drei Produkte |

Ergebnis am 31.12.2026: **48 OK, 0 FEHLER**.

## Probleme und Lösungen

| Problem | Ursache | Lösung |
|---|---|---|
| Container nicht vom Server aus erreichbar | Die THM-Firewall verwirft ausgehende Pakete an alle privaten Netze (`10/8`, `172.16/12`, `192.168/16`), also auch an Docker-Netze | `network_mode: host` für alle Dienste; Dienste sprechen sich über `localhost` an |
| PostgreSQL ließ Anmeldungen über `localhost` **ohne Passwort** zu | Das offizielle Image vertraut `127.0.0.1` (`trust`); im Host-Modus ist das der ganze Server mit mehreren Benutzern | `POSTGRES_INITDB_ARGS: "--auth-host=scram-sha-256"` |
| Port 8080 doppelt belegt | Airflow (in OpenMetadata) hat 8080 fest im Startskript, cAdvisor (Monitoring-Lab) nutzte 8080 | cAdvisor auf 8081 verlegt (`-port=8081`, Prometheus-Ziel und Healthcheck angepasst) |
| bekannte Standard-Passwörter in OpenMetadata (`password`, `admin/admin`, `openmetadata_password`) | Vorgaben der offiziellen Compose-Datei und des Images | zufällige Passwörter in `.env`; `zz-passwoerter.sql` ändert die Datenbank-Passwörter nach dem Init-Skript des Images; Admin-Passwort per API geändert; PostgreSQL und Elasticsearch lauschen nur auf `localhost` |
| Profiler zeigte eine veraltete Zeilenzahl | OpenMetadata liest bei PostgreSQL die Schätzung `pg_class.reltuples`, die nur nach `ANALYZE` aktualisiert wird (Standard: nach 10 % Änderungen) | `autovacuum_analyze_threshold = 50` pro Tabelle: Statistiken nach je 50 geänderten Zeilen aktualisiert |
| Profiler-Pipeline ließ sich nicht deployen | Parameter `generateSampleData` gibt es in Version 2.1 nicht mehr | Konfiguration an das Schema von 2.1.2 angepasst |

## Bekannte Grenzen (nächste Schritte)

- Der Katalog ist **zentral**: OpenMetadata greift direkt auf alle drei Datenbanken zu. Der nächste Schritt wäre ein **föderiertes** Modell (jede Domäne veröffentlicht ihre Metadaten selbst) bzw. ein Data Space mit Verträgen und Zugriffskontrolle (EDC, Keycloak, OPA).
- Alle Akteure laufen auf demselben Server; die Trennung ist logisch (eigene Projekte, Datenbanken, Benutzer), nicht physisch.
- OpenMetadata kann Datenprodukte als **ODPS** (Open Data Product Standard) exportieren und **Data Contracts** verwalten: noch nicht genutzt.
