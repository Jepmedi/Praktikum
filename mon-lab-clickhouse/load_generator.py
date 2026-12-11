"""Petit générateur de charge pour ClickHouse.

Toutes les N secondes, le script :
  1. insère un lot de lignes dans la table `test_load` (écriture),
  2. lit le nombre total de lignes (lecture).
Il s'arrête tout seul au bout de la durée choisie, ou avec Ctrl+C.

Exemples :
    python load_generator.py                          # 1 cycle toutes les 15 s pendant 5 min
    python load_generator.py --interval 5 --duration 2m
    python load_generator.py --interval 1 --duration 30s --rows 50000

Aucune bibliothèque à installer : on parle à ClickHouse par son interface HTTP (port 8123).
"""

import argparse
import base64
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime


def parse_duration(text):
    """Convertit '30s', '5m', '1h' ou '90' (secondes) en secondes."""
    text = text.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600}
    if text[-1] in units:
        return float(text[:-1]) * units[text[-1]]
    return float(text)


class ClickHouse:
    def __init__(self, url, user, password):
        self.url = url.rstrip("/") + "/"
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}"}

    def query(self, sql, data=None):
        """Envoie une requête SQL. `data` = contenu envoyé après la requête (pour les INSERT)."""
        if data is None:
            url, body = self.url, sql.encode()
        else:
            url = self.url + "?" + urllib.parse.urlencode({"query": sql})
            body = data.encode()
        req = urllib.request.Request(url, data=body, headers=self.headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode().strip()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"ClickHouse a répondu {e.code} : {e.read().decode().strip()}") from None


def create_table(ch):
    ch.query("""
        CREATE TABLE IF NOT EXISTS test_load (
            ts     DateTime,
            sensor String,
            value  Float64
        )
        ENGINE = MergeTree
        ORDER BY ts
    """)


def insert_batch(ch, rows):
    """Génère `rows` lignes en Python et les envoie à ClickHouse en une seule requête."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = (
        json.dumps({"ts": now, "sensor": f"sensor_{random.randint(1, 10)}", "value": random.uniform(0, 100)})
        for _ in range(rows)
    )
    ch.query("INSERT INTO test_load FORMAT JSONEachRow", "\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description="Écrit dans ClickHouse à intervalle régulier.")
    parser.add_argument("--interval", type=float, default=15, help="secondes entre deux cycles (défaut : 15)")
    parser.add_argument("--duration", default="5m", help="durée totale : 30s, 5m, 1h... (défaut : 5m)")
    parser.add_argument("--rows", type=int, default=1000, help="lignes insérées par cycle (défaut : 1000)")
    parser.add_argument("--url", default="http://localhost:8123", help="adresse HTTP de ClickHouse")
    parser.add_argument("--user", default="default")
    parser.add_argument("--password", default=os.environ.get("CLICKHOUSE_PASSWORD", "test"))
    args = parser.parse_args()

    duration = parse_duration(args.duration)
    ch = ClickHouse(args.url, args.user, args.password)

    print(f"Connexion OK, ClickHouse {ch.query('SELECT version()')}")
    create_table(ch)
    print(f"Démarrage : {args.rows} lignes toutes les {args.interval:g} s pendant {duration:g} s (Ctrl+C pour arrêter)\n")

    start = time.monotonic()
    cycles = 0
    try:
        while time.monotonic() - start < duration:
            cycle_start = time.monotonic()

            insert_batch(ch, args.rows)
            total = ch.query("SELECT count() FROM test_load")
            cycles += 1

            took_ms = (time.monotonic() - cycle_start) * 1000
            elapsed = time.monotonic() - start
            print(f"[{datetime.now():%H:%M:%S}] cycle {cycles:>3} | +{args.rows} lignes en {took_ms:6.0f} ms "
                  f"| total dans la table : {total} | {elapsed:5.0f}/{duration:g} s")

            # attend le prochain cycle, sans dépasser la durée totale
            remaining = duration - (time.monotonic() - start)
            time.sleep(max(0, min(args.interval - (time.monotonic() - cycle_start), remaining)))
    except KeyboardInterrupt:
        print("\nArrêté avec Ctrl+C.")

    print(f"\nTerminé : {cycles} cycles, {cycles * args.rows} lignes insérées en {time.monotonic() - start:.0f} s.")


if __name__ == "__main__":
    main()
