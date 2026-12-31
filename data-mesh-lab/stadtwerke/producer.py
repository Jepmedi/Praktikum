"""
Producer fuer das Datenprodukt "stromverbrauch" (Stadtwerke Musterstadt).

Schreibt alle INTERVAL_SECONDS Sekunden eine Messung pro Stadtteil in
data_products.stromverbrauch. Die Werte folgen einem Tagesprofil:
Morgen- und Abendspitze in Wohngebieten, Tagesbetrieb im Industriegebiet.
"""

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
DB_PORT = int(os.getenv("DB_PORT", "5433"))
DB_NAME = os.getenv("DB_NAME", "stadtwerke")
DB_USER = os.getenv("DB_USER", "stadtwerke_producer")
DB_PASSWORD = os.environ["DB_PASSWORD"]  # Pflicht, absichtlich ohne Default
INTERVAL_SECONDS = int(os.getenv("INTERVAL_SECONDS", "60"))
BACKFILL_HOURS = int(os.getenv("BACKFILL_HOURS", "0"))

LOCAL_TZ = ZoneInfo("Europe/Berlin")

# Stadtteil -> (Anzahl Zaehler, mittlere Leistung pro Zaehler in kW, Profiltyp)
STADTTEILE = {
    "Altstadt":        (4200, 0.45, "wohnen"),
    "Nordviertel":     (6800, 0.40, "wohnen"),
    "Suedstadt":       (5900, 0.42, "wohnen"),
    "Westend":         (3700, 0.50, "wohnen"),
    "Industriegebiet": (850, 18.0, "industrie"),
    "Neubaugebiet":    (2600, 0.38, "wohnen"),
}

# Faktor pro Stunde (0 bis 23 Uhr, Ortszeit) relativ zur mittleren Leistung
PROFIL = {
    "wohnen": [
        0.55, 0.50, 0.48, 0.47, 0.48, 0.55, 0.80, 1.15, 1.20, 1.00, 0.90, 0.95,
        1.05, 1.00, 0.90, 0.90, 1.00, 1.25, 1.50, 1.60, 1.50, 1.30, 1.00, 0.75,
    ],
    "industrie": [
        0.45, 0.45, 0.45, 0.45, 0.50, 0.80, 1.30, 1.50, 1.55, 1.55, 1.55, 1.50,
        1.40, 1.50, 1.55, 1.50, 1.35, 1.00, 0.70, 0.55, 0.50, 0.45, 0.45, 0.45,
    ],
}

INSERT_SQL = """
    INSERT INTO data_products.stromverbrauch
        (messzeitpunkt, stadtteil, verbrauch_kwh, anzahl_zaehler)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (messzeitpunkt, stadtteil) DO NOTHING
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


def profilfaktor(typ, zeitpunkt):
    """Faktor fuer die Ortszeit, linear zwischen den vollen Stunden interpoliert."""
    lokal = zeitpunkt.astimezone(LOCAL_TZ)
    stunde = lokal.hour + lokal.minute / 60
    werte = PROFIL[typ]
    h0 = int(stunde)
    h1 = (h0 + 1) % 24
    faktor = werte[h0] + (werte[h1] - werte[h0]) * (stunde - h0)
    if typ == "industrie" and lokal.weekday() >= 5:  # Samstag oder Sonntag
        faktor *= 0.4
    return faktor


def messung(zeitpunkt):
    """Erzeugt eine Zeile pro Stadtteil fuer den gegebenen Zeitpunkt."""
    zeilen = []
    for stadtteil, (zaehler, kw_pro_zaehler, typ) in STADTTEILE.items():
        leistung_kw = zaehler * kw_pro_zaehler * profilfaktor(typ, zeitpunkt)
        leistung_kw *= random.uniform(0.95, 1.05)  # Rauschen +-5 %
        kwh = leistung_kw * INTERVAL_SECONDS / 3600  # kW * Stunden = kWh
        zeilen.append((zeitpunkt, stadtteil, round(kwh, 2), zaehler))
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
    """Fuellt eine leere Tabelle mit Messwerten der letzten BACKFILL_HOURS Stunden."""
    if BACKFILL_HOURS <= 0:
        return
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM data_products.stromverbrauch")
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
    print(f"Producer Stadtwerke: {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}, "
          f"Intervall {INTERVAL_SECONDS} s, {len(STADTTEILE)} Stadtteile")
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
            summe = sum(zeile[2] for zeile in zeilen)
            print(f"{naechster:%Y-%m-%d %H:%M:%S} UTC: {len(zeilen)} Zeilen, "
                  f"gesamt {summe:.1f} kWh")
        except psycopg.Error as fehler:
            print(f"Fehler beim Schreiben ({fehler}), verbinde neu")
            conn.close()
            conn = verbinden()
        naechster += timedelta(seconds=INTERVAL_SECONDS)

    conn.close()
    print("Producer beendet")


if __name__ == "__main__":
    main()
