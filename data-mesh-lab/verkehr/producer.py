"""
Producer fuer das Datenprodukt "verkehrszaehlung" (Verkehr Musterstadt).

Schreibt alle INTERVAL_SECONDS Sekunden einen Zaehlwert pro Zaehlstelle in
data_products.verkehrszaehlung. Die Werte folgen einem Tagesprofil:
Berufsverkehr morgens und nachmittags, Lkw vor allem werktags tagsueber,
viele Fahrraeder in der Altstadt, viele Lkw im Industriegebiet.
Zur Hauptverkehrszeit sinkt die Durchschnittsgeschwindigkeit (Stau).
"""

import math
import os
import random
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import psycopg

# --- Konfiguration (aus Umgebungsvariablen) ---------------------------------
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5434"))
DB_NAME = os.getenv("DB_NAME", "verkehr")
DB_USER = os.getenv("DB_USER", "verkehr_producer")
DB_PASSWORD = os.environ["DB_PASSWORD"]  # Pflicht, absichtlich ohne Default
INTERVAL_SECONDS = int(os.getenv("INTERVAL_SECONDS", "60"))
BACKFILL_HOURS = int(os.getenv("BACKFILL_HOURS", "0"))

LOCAL_TZ = ZoneInfo("Europe/Berlin")

# Zaehlstelle -> (Stadtteil, Pkw/min, Lkw/min, Fahrraeder/min, erlaubte km/h)
# Die Mengen gelten fuer Faktor 1.0 (normaler Tagesverkehr) und eine Minute.
ZAEHLSTELLEN = {
    "ZS-01": ("Altstadt",         8, 0.3, 6.0, 30),  # Marktstrasse, Tempo 30
    "ZS-02": ("Nordviertel",     25, 1.5, 3.0, 50),  # Nordring
    "ZS-03": ("Nordviertel",      6, 0.2, 2.0, 30),  # Wohnstrasse
    "ZS-04": ("Suedstadt",       18, 1.0, 3.0, 50),
    "ZS-05": ("Westend",         14, 0.6, 4.0, 50),
    "ZS-06": ("Industriegebiet", 12, 6.0, 0.5, 50),  # Hafenstrasse
    "ZS-07": ("Industriegebiet", 35, 8.0, 0.2, 80),  # Zubringer zur Bundesstrasse
    "ZS-08": ("Neubaugebiet",    10, 0.4, 2.5, 50),
}

# Faktor pro Stunde (0 bis 23 Uhr, Ortszeit) je Fahrzeugart
PROFIL = {
    "pkw": [
        0.10, 0.06, 0.05, 0.05, 0.10, 0.30, 0.80, 1.60, 1.50, 1.00, 0.85, 0.90,
        1.00, 0.95, 0.95, 1.10, 1.50, 1.65, 1.30, 0.90, 0.65, 0.50, 0.35, 0.20,
    ],
    "lkw": [
        0.15, 0.10, 0.10, 0.15, 0.35, 0.80, 1.30, 1.50, 1.50, 1.45, 1.40, 1.35,
        1.25, 1.35, 1.40, 1.35, 1.20, 0.95, 0.60, 0.40, 0.30, 0.25, 0.20, 0.15,
    ],
    "rad": [
        0.02, 0.01, 0.01, 0.01, 0.03, 0.15, 0.70, 1.80, 1.40, 0.80, 0.70, 0.80,
        1.00, 0.90, 0.90, 1.20, 1.70, 1.80, 1.40, 0.90, 0.60, 0.35, 0.15, 0.05,
    ],
}
SPITZE_PKW = max(PROFIL["pkw"])

# Am Wochenende: weniger Berufsverkehr, kaum Lkw
WOCHENENDE = {"pkw": 0.7, "lkw": 0.25, "rad": 0.9}

INSERT_SQL = """
    INSERT INTO data_products.verkehrszaehlung
        (messzeitpunkt, zaehlstelle_id, stadtteil, anzahl_pkw, anzahl_lkw,
         anzahl_fahrrad, durchschnitt_kmh)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (messzeitpunkt, zaehlstelle_id) DO NOTHING
"""

# --- Sauberes Beenden bei "docker stop" (SIGTERM) oder Strg+C (SIGINT) -------
laeuft = True


def stoppen(signum, frame):
    global laeuft
    laeuft = False


signal.signal(signal.SIGTERM, stoppen)
signal.signal(signal.SIGINT, stoppen)


# --- Datenerzeugung ---------------------------------------------------------
def auf_intervall(t):
    """Rundet einen Zeitpunkt auf ein Vielfaches von INTERVAL_SECONDS ab."""
    sekunden = int(t.timestamp()) // INTERVAL_SECONDS * INTERVAL_SECONDS
    return datetime.fromtimestamp(sekunden, timezone.utc)


def profilfaktor(art, zeitpunkt):
    """Faktor fuer die Ortszeit, linear zwischen den vollen Stunden interpoliert."""
    lokal = zeitpunkt.astimezone(LOCAL_TZ)
    stunde = lokal.hour + lokal.minute / 60
    werte = PROFIL[art]
    h0 = int(stunde)
    h1 = (h0 + 1) % 24
    faktor = werte[h0] + (werte[h1] - werte[h0]) * (stunde - h0)
    if lokal.weekday() >= 5:  # Samstag oder Sonntag
        faktor *= WOCHENENDE[art]
    return faktor


def zaehlen(mittelwert):
    """Zufaellige ganze Anzahl um den Mittelwert (Streuung wie bei echten Zaehlungen)."""
    if mittelwert <= 0:
        return 0
    return max(0, round(random.gauss(mittelwert, math.sqrt(mittelwert))))


def messung(zeitpunkt):
    """Erzeugt eine Zeile pro Zaehlstelle fuer den gegebenen Zeitpunkt."""
    minuten = INTERVAL_SECONDS / 60
    f_pkw = profilfaktor("pkw", zeitpunkt)
    f_lkw = profilfaktor("lkw", zeitpunkt)
    f_rad = profilfaktor("rad", zeitpunkt)

    zeilen = []
    for zs_id, (stadtteil, pkw, lkw, rad, tempo) in ZAEHLSTELLEN.items():
        anzahl_pkw = zaehlen(pkw * f_pkw * minuten)
        anzahl_lkw = zaehlen(lkw * f_lkw * minuten)
        anzahl_rad = zaehlen(rad * f_rad * minuten)

        if anzahl_pkw + anzahl_lkw == 0:
            kmh = None  # ohne Kfz gibt es keine Durchschnittsgeschwindigkeit
        else:
            # Je mehr Verkehr, desto langsamer: zur Spitze etwa 65 % des Tempos
            auslastung = f_pkw / SPITZE_PKW
            kmh = tempo * (1 - 0.35 * auslastung) + random.gauss(0, 2)
            kmh = round(min(130, max(5, kmh)), 1)

        zeilen.append((zeitpunkt, zs_id, stadtteil, anzahl_pkw, anzahl_lkw, anzahl_rad, kmh))
    return zeilen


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


def schreiben(conn, zeilen):
    """Schreibt alle Zeilen in einer Transaktion: alles oder nichts."""
    with conn.cursor() as cur:
        cur.executemany(INSERT_SQL, zeilen)
    conn.commit()


def backfill(conn):
    """Fuellt eine leere Tabelle mit Zaehlwerten der letzten BACKFILL_HOURS Stunden."""
    if BACKFILL_HOURS <= 0:
        return
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM data_products.verkehrszaehlung")
        if cur.fetchone()[0] > 0:
            print("Backfill uebersprungen: die Tabelle enthaelt bereits Daten")
            return
    jetzt = auf_intervall(datetime.now(timezone.utc))
    t = jetzt - timedelta(hours=BACKFILL_HOURS)
    zeilen = []
    while t < jetzt:
        zeilen.extend(messung(t))
        t += timedelta(seconds=INTERVAL_SECONDS)
    schreiben(conn, zeilen)
    print(f"Backfill: {len(zeilen)} Zeilen fuer die letzten {BACKFILL_HOURS} h geschrieben")


# --- Hauptschleife -----------------------------------------------------------
def main():
    print(f"Producer Verkehr: {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}, "
          f"Intervall {INTERVAL_SECONDS} s, {len(ZAEHLSTELLEN)} Zaehlstellen")
    conn = verbinden()
    backfill(conn)

    naechster = auf_intervall(datetime.now(timezone.utc)) + timedelta(seconds=INTERVAL_SECONDS)
    while laeuft:
        # In kleinen Schritten warten, damit ein Stop-Signal sofort wirkt
        while laeuft and datetime.now(timezone.utc) < naechster:
            time.sleep(0.5)
        if not laeuft:
            break

        zeilen = messung(naechster)
        try:
            schreiben(conn, zeilen)
            kfz = sum(zeile[3] + zeile[4] for zeile in zeilen)
            rad = sum(zeile[5] for zeile in zeilen)
            print(f"{naechster:%Y-%m-%d %H:%M:%S} UTC: {len(zeilen)} Zeilen, "
                  f"{kfz} Kfz, {rad} Fahrraeder")
        except psycopg.Error as fehler:
            print(f"Fehler beim Schreiben ({fehler}), verbinde neu")
            conn.close()
            conn = verbinden()
        naechster += timedelta(seconds=INTERVAL_SECONDS)

    conn.close()
    print("Producer beendet")


if __name__ == "__main__":
    main()
