# Data-Mesh-Lab – Schritt 1: Szenario und Datenprodukte

**Aufgabe:** Eine verteilte Struktur aufbauen, in der Datenprodukte periodisch befüllt und mit OpenMetadata „veröffentlicht“ werden.

Dieses Dokument legt fest, **welche Akteure** es gibt, **welche Datenprodukte** sie anbieten und **wie** diese aufgebaut sind. Die Umsetzung folgt in den nächsten Schritten.

---

## 1. Szenario: Smart City „Musterstadt“

Drei voneinander unabhängige Organisationen einer fiktiven Stadt stellen jeweils eigene Daten als Datenprodukte bereit. Jede Organisation betreibt ihre **eigene Infrastruktur** und ist allein für ihre Daten verantwortlich (*Domain Ownership*).

| Akteur (Domäne) | Rolle | Datenprodukt |
|---|---|---|
| **Stadtwerke** | Strom-, Wasser- und Gasversorgung | `stromverbrauch` |
| **Verkehr** | Verkehrsplanung und -steuerung | `verkehrszaehlung` |
| **Verwaltung** | Stadtverwaltung, Bürgerservice | `buergeranfragen` |

Alle Daten sind **simuliert** (von einem Skript erzeugt). Stadt und Stadtteile sind fiktiv.

### Gemeinsamer Bezug: die Stadtteile

Alle drei Datenprodukte verwenden dieselben Stadtteil-Namen. Dadurch lassen sich die Produkte später **domänenübergreifend kombinieren** (z. B. „Stromverbrauch und Bürgeranfragen pro Stadtteil“ mit föderierten Abfragen über Trino).

`Altstadt`, `Nordviertel`, `Suedstadt`, `Westend`, `Industriegebiet`, `Neubaugebiet`

---

## 2. Die Datenprodukte

Jedes Datenprodukt wird nach demselben Steckbrief beschrieben. Diese Angaben werden später in OpenMetadata eingetragen (Beschreibung, Owner, Domäne, Tags) und können als Grundlage für einen *Data Contract* dienen.

### 2.1 Stadtwerke – `stromverbrauch`

| Eigenschaft | Wert |
|---|---|
| Domäne / Owner | Stadtwerke / Team Stadtwerke |
| Beschreibung | Stromverbrauch pro Stadtteil, gemessen in festen Intervallen über die Smart Meter der Haushalte und Betriebe. |
| Aktualisierung | alle 60 Sekunden ein neuer Messwert pro Stadtteil (6 Zeilen) |
| Klassifikation | öffentlich (aggregiert, kein Personenbezug) |
| Schnittstelle | Tabelle `data_products.stromverbrauch` in der PostgreSQL-Datenbank der Stadtwerke |

| Spalte | Typ | Beschreibung | Regel |
|---|---|---|---|
| `messzeitpunkt` | `TIMESTAMPTZ` | Zeitpunkt der Messung | nicht leer |
| `stadtteil` | `TEXT` | Name des Stadtteils | einer der 6 Stadtteile |
| `verbrauch_kwh` | `NUMERIC(10,2)` | Verbrauch im Intervall in kWh | ≥ 0 |
| `anzahl_zaehler` | `INTEGER` | Anzahl der gemeldeten Zähler | > 0 |

**Simulation:** Tagesverlauf mit Spitzen morgens (7–9 Uhr) und abends (18–21 Uhr); das Industriegebiet verbraucht tagsüber deutlich mehr als die Wohngebiete.

### 2.2 Verkehr – `verkehrszaehlung`

| Eigenschaft | Wert |
|---|---|
| Domäne / Owner | Verkehr / Team Verkehr |
| Beschreibung | Anzahl der Fahrzeuge an Zählstellen der Stadt, getrennt nach Fahrzeugart, mit Durchschnittsgeschwindigkeit. |
| Aktualisierung | alle 60 Sekunden ein Zählwert pro Zählstelle |
| Klassifikation | öffentlich (keine Kennzeichen, kein Personenbezug) |
| Schnittstelle | Tabelle `data_products.verkehrszaehlung` in der PostgreSQL-Datenbank des Verkehrs |

| Spalte | Typ | Beschreibung | Regel |
|---|---|---|---|
| `messzeitpunkt` | `TIMESTAMPTZ` | Ende des Zählintervalls | nicht leer |
| `zaehlstelle_id` | `TEXT` | Kennung der Zählstelle (z. B. `ZS-01`) | nicht leer |
| `stadtteil` | `TEXT` | Stadtteil der Zählstelle | einer der 6 Stadtteile |
| `anzahl_pkw` | `INTEGER` | Pkw im Intervall | ≥ 0 |
| `anzahl_lkw` | `INTEGER` | Lkw im Intervall | ≥ 0 |
| `anzahl_fahrrad` | `INTEGER` | Fahrräder im Intervall | ≥ 0 |
| `durchschnitt_kmh` | `NUMERIC(5,1)` | mittlere Geschwindigkeit | 0–130; leer, wenn kein Kfz gezählt wurde |

**Simulation:** 8 Zählstellen; Berufsverkehr morgens und nachmittags; mehr Lkw im Industriegebiet, mehr Fahrräder in der Altstadt.

### 2.3 Verwaltung – `buergeranfragen`

| Eigenschaft | Wert |
|---|---|
| Domäne / Owner | Verwaltung / Team Verwaltung |
| Beschreibung | Anfragen und Meldungen von Bürgerinnen und Bürgern (z. B. Straßenschäden), mit Kategorie, Stadtteil und Bearbeitungsstatus. |
| Aktualisierung | alle 60 Sekunden 0–5 neue Anfragen; offene Anfragen wechseln im Lauf der Zeit ihren Status |
| Klassifikation | intern – **ohne personenbezogene Daten** (Name, Adresse, Kontakt werden bewusst nicht veröffentlicht) |
| Schnittstelle | Tabelle `data_products.buergeranfragen` in der PostgreSQL-Datenbank der Verwaltung |

| Spalte | Typ | Beschreibung | Regel |
|---|---|---|---|
| `anfrage_id` | `UUID` | eindeutige Kennung | Primärschlüssel |
| `eingangszeit` | `TIMESTAMPTZ` | Zeitpunkt des Eingangs | nicht leer |
| `kategorie` | `TEXT` | `Strassenschaden`, `Abfall`, `Beleuchtung`, `Laerm`, `Gruenflaechen`, `Sonstiges` | einer der Werte |
| `stadtteil` | `TEXT` | betroffener Stadtteil | einer der 6 Stadtteile |
| `status` | `TEXT` | `offen`, `in_bearbeitung`, `erledigt` | einer der Werte |
| `erledigt_am` | `TIMESTAMPTZ` | Zeitpunkt der Erledigung | nur bei `erledigt` gesetzt |

**Simulation:** Anfragen treffen unregelmäßig ein (tagsüber mehr als nachts); ein Teil der offenen Anfragen wird bei jedem Durchlauf weiterbearbeitet bzw. erledigt, aber nur während der Dienstzeit (Mo–Fr, 7–16 Uhr). Damit gibt es neben `INSERT` auch `UPDATE`.

**Regeln in der Datenbank:** Status nur in der Reihenfolge `offen` → `in_bearbeitung` → `erledigt` (Trigger); `erledigt_am` genau dann gesetzt, wenn `erledigt`, und nicht vor `eingangszeit` (CHECK). Der Producer darf nur `status` und `erledigt_am` ändern (Rechte auf Spaltenebene) und nichts löschen.

---

## 3. Technische Festlegungen

| Thema | Entscheidung | Begründung |
|---|---|---|
| Infrastruktur | **ein eigenes Docker-Compose-Projekt pro Akteur** (`stadtwerke/`, `verkehr/`, `verwaltung/`) | simuliert getrennte Organisationen mit eigener Infrastruktur |
| Datenhaltung | **PostgreSQL 16**, eine eigene Instanz pro Akteur | in der Technologieliste vorgesehen, gut von OpenMetadata unterstützt |
| Datenbank / Schema | Datenbank = Name der Domäne, Schema `data_products` | einheitliche Struktur, klare Trennung von internen Tabellen |
| Befüllung | Python-Skript pro Akteur, läuft als eigener Container in einer Schleife (Intervall konfigurierbar, Standard 60 s) | entspricht „periodisch befüllen“, Prinzip wie `load_generator.py` |
| Zugriff für den Katalog | je Akteur ein **eigener Lese-Benutzer** (`openmetadata_reader`, nur `SELECT`) | der Katalog darf lesen, aber nichts verändern |
| Zugriff für die Befüllung | je Akteur ein **Schreib-Benutzer** (`<domäne>_producer`, nur `SELECT` + `INSERT`) | das Skript braucht keine Admin-Rechte (Prinzip der minimalen Rechte) |
| Authentifizierung | Passwort (`scram-sha-256`) auch für Verbindungen über `localhost` (`POSTGRES_INITDB_ARGS`) | wegen `network_mode: host` ist `localhost` der ganze Server; das Standard-Image würde dort ohne Passwort vertrauen |
| Geheimnisse | Passwörter nur in `.env` (Rechte `600`, nicht im Git) | `docker-compose.yml` und `init.sql` enthalten keine Passwörter und können veröffentlicht werden |
| Katalog | **OpenMetadata, zunächst zentral** (eine Instanz für alle Akteure) | einfacher Einstieg; Vergleichsbasis für ein späteres föderiertes Modell |
| Netzwerk auf dem THM-Server | je Akteur ein eigener Port für PostgreSQL: Stadtwerke `5433`, Verkehr `5434`, Verwaltung `5435` | die THM-Firewall blockiert Docker-Adressen (`172.16.0.0/12`); Details in Schritt 5 |

### Geplante Ordnerstruktur

```
data-mesh-lab/
├── SZENARIO.md            ← dieses Dokument
├── stadtwerke/
│   ├── docker-compose.yml
│   ├── .env               ← Passwörter (nicht im Git)
│   ├── init.sql           ← Schema, Tabelle, Lese- und Schreib-Benutzer
│   ├── Dockerfile         ← Image für den Producer
│   └── producer.py        ← periodische Befüllung
├── verkehr/               (gleicher Aufbau)
├── verwaltung/            (gleicher Aufbau)
└── openmetadata/
    └── docker-compose.yml
```

---

## 4. Nächste Schritte

1. ~~Szenario und Datenprodukte festlegen~~ ✅
2. ~~Ersten Akteur (Stadtwerke) aufbauen: PostgreSQL + Befüllungsskript, prüfen, dass regelmäßig Daten ankommen~~ ✅
3. ~~Verkehr und Verwaltung nach demselben Muster aufbauen~~ ✅
4. ~~OpenMetadata auf dem Server installieren~~ ✅ (Version 2.1.2, Host-Modus)
5. ~~Die drei Datenbanken in OpenMetadata anbinden (geplante Ingestion)~~ ✅ (Metadaten alle 30 min, Profiler alle 15 min)
6. ~~Domänen, Datenprodukte, Owner und Beschreibungen in OpenMetadata pflegen~~ ✅ (per Skript `openmetadata/katalog_einrichten.py`)
7. Prüfen und dokumentieren ✅ Suche und Aktualisierung geprüft, Dokumentation in [README.md](README.md); Screenshots der Weboberfläche noch offen
