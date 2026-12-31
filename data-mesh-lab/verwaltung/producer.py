"""
Producer fuer das Datenprodukt "buergeranfragen" (Verwaltung Musterstadt).

Bei jedem Durchlauf (alle INTERVAL_SECONDS Sekunden):
  1. ein Teil der Anfragen "in_bearbeitung" wird erledigt      (UPDATE)
  2. ein Teil der "offenen" Anfragen wird in Bearbeitung genommen (UPDATE)
  3. 0 bis 5 neue Anfragen gehen ein                              (INSERT)

Bearbeitet wird nur waehrend der Dienstzeit (Mo-Fr, 7-16 Uhr). Anfragen
kommen rund um die Uhr, tagsueber aber deutlich mehr als nachts.
"""

import math
import os
import random
import signal
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import psycopg

# --- Konfiguration (aus Umgebungsvariablen) ---------------------------------
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5435"))
DB_NAME = os.getenv("DB_NAME", "verwaltung")
DB_USER = os.getenv("DB_USER", "verwaltung_producer")
DB_PASSWORD = os.environ["DB_PASSWORD"]  # Pflicht, absichtlich ohne Default
INTERVAL_SECONDS = int(os.getenv("INTERVAL_SECONDS", "60"))
BACKFILL_HOURS = int(os.getenv("BACKFILL_HOURS", "0"))

LOCAL_TZ = ZoneInfo("Europe/Berlin")
MAX_NEUE_ANFRAGEN = 5

# Wie viele Anfragen aus welchem Stadtteil kommen (ungefaehr nach Einwohnerzahl)
STADTTEIL_GEWICHT = {
    "Altstadt": 14, "Nordviertel": 24, "Suedstadt": 21,
    "Westend": 13, "Industriegebiet": 6, "Neubaugebiet": 9,
}

# Wie haeufig jede Kategorie normalerweise ist
KATEGORIE_GEWICHT = {
    "Strassenschaden": 25, "Abfall": 22, "Beleuchtung": 15,
    "Laerm": 13, "Gruenflaechen": 12, "Sonstiges": 13,
}

# Besonderheiten einzelner Stadtteile (Faktor auf das Kategorie-Gewicht)
BESONDERHEITEN = {
    "Altstadt": {"Laerm": 2.5},                                # Kneipen, Veranstaltungen
    "Industriegebiet": {"Abfall": 2.0, "Strassenschaden": 1.5},  # Lkw-Verkehr
    "Neubaugebiet": {"Gruenflaechen": 1.8},                    # neue Parks und Baeume
}

# Mittlere Anzahl neuer Anfragen pro Minute, je Stunde (0 bis 23 Uhr, Ortszeit)
EINGANG_PRO_MINUTE = [
    0.05, 0.03, 0.02, 0.02, 0.03, 0.08, 0.25, 0.60, 1.00, 1.20, 1.20, 1.10,
    1.00, 1.00, 1.00, 0.90, 0.80, 0.70, 0.60, 0.50, 0.40, 0.30, 0.15, 0.08,
]

# Wahrscheinlichkeit pro Minute waehrend der Dienstzeit, dass eine Anfrage weitergeht
P_BEGINNEN = 0.012   # offen -> in_bearbeitung   (im Mittel nach ca. 1,4 Dienststunden)
P_ERLEDIGEN = 0.008  # in_bearbeitung -> erledigt (im Mittel nach ca. 2 Dienststunden)

INSERT_SQL = """
    INSERT INTO data_products.buergeranfragen
        (anfrage_id, eingangszeit, kategorie, stadtteil, status, erledigt_am)
    VALUES (%s, %s, %s, %s, 'offen', NULL)
"""

# random() von PostgreSQL entscheidet fuer jede Zeile einzeln, ob sie weitergeht
ERLEDIGEN_SQL = """
    UPDATE data_products.buergeranfragen
       SET status = 'erledigt', erledigt_am = %s
     WHERE status = 'in_bearbeitung' AND random() < %s
"""

BEGINNEN_SQL = """
    UPDATE data_products.buergeranfragen
       SET status = 'in_bearbeitung'
     WHERE status = 'offen' AND random() < %s
"""

# --- Sauberes Beenden bei "docker stop" (SIGTERM) oder Strg+C (SIGINT) -------
laeuft = True


def stoppen(signum, frame):
    global laeuft
    laeuft = False


signal.signal(signal.SIGTERM, stoppen)
signal.signal(signal.SIGINT, stoppen)


# --- Simulation ---------------------------------------------------------------
def auf_intervall(t):
    """Rundet einen Zeitpunkt auf ein Vielfaches von INTERVAL_SECONDS ab."""
    sekunden = int(t.timestamp()) // INTERVAL_SECONDS * INTERVAL_SECONDS
    return datetime.fromtimestamp(sekunden, timezone.utc)


def ist_dienstzeit(zeitpunkt):
    """Montag bis Freitag, 7:00 bis 15:59 Uhr Ortszeit."""
    lokal = zeitpunkt.astimezone(LOCAL_TZ)
    return lokal.weekday() < 5 and 7 <= lokal.hour < 16


def anzahl_neue_anfragen(zeitpunkt):
    """Zufaellige Anzahl neuer Anfragen im Intervall (0 bis MAX_NEUE_ANFRAGEN)."""
    lokal = zeitpunkt.astimezone(LOCAL_TZ)
    mittelwert = EINGANG_PRO_MINUTE[lokal.hour] * INTERVAL_SECONDS / 60
    if lokal.weekday() >= 5:  # am Wochenende melden sich weniger Leute
        mittelwert *= 0.5
    anzahl = round(random.gauss(mittelwert, math.sqrt(mittelwert)))
    return min(MAX_NEUE_ANFRAGEN, max(0, anzahl))


def neue_anfrage(zeitpunkt):
    """Erzeugt eine Anfrage, die irgendwann im letzten Intervall eingegangen ist."""
    stadtteil = random.choices(
        list(STADTTEIL_GEWICHT), weights=list(STADTTEIL_GEWICHT.values())
    )[0]
    besonderheit = BESONDERHEITEN.get(stadtteil, {})
    gewichte = [g * besonderheit.get(k, 1.0) for k, g in KATEGORIE_GEWICHT.items()]
    kategorie = random.choices(list(KATEGORIE_GEWICHT), weights=gewichte)[0]
    eingang = zeitpunkt - timedelta(seconds=random.uniform(0, INTERVAL_SECONDS))
    return (uuid.uuid4(), eingang, kategorie, stadtteil)


def durchlauf(conn, zeitpunkt):
    """Ein Simulationsschritt. Gibt (neu, begonnen, erledigt) zurueck, ohne Commit."""
    # Erst weiterbearbeiten, dann neue Anfragen anlegen: so wartet jede neue
    # Anfrage mindestens ein Intervall und springt nie zwei Stufen auf einmal.
    erledigt = begonnen = 0
    with conn.cursor() as cur:
        if ist_dienstzeit(zeitpunkt):
            cur.execute(ERLEDIGEN_SQL, (zeitpunkt, P_ERLEDIGEN))
            erledigt = cur.rowcount
            cur.execute(BEGINNEN_SQL, (P_BEGINNEN,))
            begonnen = cur.rowcount
        anfragen = [neue_anfrage(zeitpunkt) for _ in range(anzahl_neue_anfragen(zeitpunkt))]
        if anfragen:
            cur.executemany(INSERT_SQL, anfragen)
    return len(anfragen), begonnen, erledigt


def bestand(conn):
    """Anzahl Anfragen je Status, z. B. {'offen': 12, 'erledigt': 40}."""
    with conn.cursor() as cur:
        cur.execute("SELECT status, count(*) FROM data_products.buergeranfragen GROUP BY status")
        return dict(cur.fetchall())


# --- Datenbank ----------------------------------------------------------------
def verbinden():
    """Verbindet sich mit PostgreSQL und versucht es bei Fehlern alle 5 s erneut."""
    while laeuft:
        try:
            return psycopg.connect(
                host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
                user=DB_USER, password=DB_PASSWORD,
            )
        except psycopg.OperationalError as fehler:
            print(f"Keine Verbindung zur Datenbank ({fehler}), neuer Versuch in 5 s")
            time.sleep(5)
    sys.exit(0)


def backfill(conn):
    """Simuliert bei leerer Tabelle die letzten BACKFILL_HOURS Stunden Schritt fuer Schritt."""
    if BACKFILL_HOURS <= 0:
        return
    if bestand(conn):
        print("Backfill uebersprungen: die Tabelle enthaelt bereits Daten")
        conn.commit()
        return
    jetzt = auf_intervall(datetime.now(timezone.utc))
    t = jetzt - timedelta(hours=BACKFILL_HOURS)
    while t < jetzt:
        durchlauf(conn, t)
        t += timedelta(seconds=INTERVAL_SECONDS)
    conn.commit()  # die ganze Vergangenheit in einer Transaktion
    print(f"Backfill: {BACKFILL_HOURS} h simuliert, Bestand {bestand(conn)}")
    conn.commit()


# --- Hauptschleife -----------------------------------------------------------
def main():
    print(f"Producer Verwaltung: {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}, "
          f"Intervall {INTERVAL_SECONDS} s")
    conn = verbinden()
    backfill(conn)

    naechster = auf_intervall(datetime.now(timezone.utc)) + timedelta(seconds=INTERVAL_SECONDS)
    while laeuft:
        # In kleinen Schritten warten, damit ein Stop-Signal sofort wirkt
        while laeuft and datetime.now(timezone.utc) < naechster:
            time.sleep(0.5)
        if not laeuft:
            break

        try:
            neu, begonnen, erledigt = durchlauf(conn, naechster)
            conn.commit()  # INSERT und UPDATE eines Durchlaufs: alles oder nichts
            b = bestand(conn)
            conn.commit()
            print(f"{naechster:%Y-%m-%d %H:%M:%S} UTC: {neu} neu, {begonnen} begonnen, "
                  f"{erledigt} erledigt | offen {b.get('offen', 0)}, "
                  f"in Bearbeitung {b.get('in_bearbeitung', 0)}, erledigt {b.get('erledigt', 0)}")
        except psycopg.Error as fehler:
            print(f"Fehler im Durchlauf ({fehler}), verbinde neu")
            conn.close()
            conn = verbinden()
        naechster += timedelta(seconds=INTERVAL_SECONDS)

    conn.close()
    print("Producer beendet")


if __name__ == "__main__":
    main()
