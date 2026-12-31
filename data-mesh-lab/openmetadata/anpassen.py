"""
Passt die offizielle docker-compose-postgres.yml von OpenMetadata an den THM-Server an:
  - alle Dienste mit network_mode: host (die THM-Firewall blockiert Docker-Netze)
  - ports/expose/networks entfernen (im Host-Modus wirkungslos bzw. verboten)
  - PostgreSQL und Elasticsearch nur auf localhost, Passwort auch fuer localhost
  - Standard-Passwoerter durch Werte aus .env ersetzen
Aufruf: python3 anpassen.py docker-compose.official.yml docker-compose.yml
"""
import sys

quelle, ziel = sys.argv[1], sys.argv[2]
zeilen = open(quelle, encoding="utf-8").read().splitlines()

aus = []
dienst = None
i = 0
while i < len(zeilen):
    z = zeilen[i]

    # veraltetes "version:" und den Netzwerk-Block am Ende weglassen
    if z.startswith("version:"):
        i += 1
        continue
    if z.startswith("networks:"):
        break

    if z.startswith("  ") and not z.startswith("   ") and z.rstrip().endswith(":"):
        dienst = z.strip()[:-1]

    # ports:, expose:, networks: samt ihrer Listeneintraege entfernen
    if z in ("    ports:", "    expose:", "    networks:"):
        i += 1
        while i < len(zeilen) and zeilen[i].startswith("      - "):
            i += 1
        continue

    # PostgreSQL: Passwort aus .env, nur localhost, Passwortpflicht auch lokal
    if dienst == "postgresql":
        if z.strip() == "POSTGRES_PASSWORD: password":
            aus.append("      POSTGRES_PASSWORD: ${OM_POSTGRES_PASSWORD}")
            aus.append('      POSTGRES_INITDB_ARGS: "--auth-host=scram-sha-256"')
            aus.append("      OM_DB_PASSWORD: ${DB_USER_PASSWORD}")
            aus.append("      AIRFLOW_DB_PASSWORD: ${AIRFLOW_DB_PASSWORD}")
            i += 1
            continue
        if z.strip() == 'command: "--work_mem=10MB"':
            aus.append('    command: "--work_mem=10MB --listen_addresses=localhost"')
            i += 1
            continue
        if z.strip() == "- ./docker-volume/db-data-postgres:/var/lib/postgresql/data":
            aus.append(z)
            aus.append("     - ./init/zz-passwoerter.sql:/docker-entrypoint-initdb.d/zz-passwoerter.sql:ro")
            i += 1
            continue

    # Elasticsearch: nur auf localhost lauschen
    if dienst == "elasticsearch" and z.strip() == "- discovery.type=single-node":
        aus.append(z)
        aus.append("      - network.host=127.0.0.1")
        i += 1
        continue

    # Airflow: eigenes Admin-Passwort statt admin/admin
    if dienst == "ingestion" and z.strip().startswith("AIRFLOW__CORE__EXECUTOR:"):
        aus.append(z)
        aus.append("      AIRFLOW_ADMIN_PASSWORD: ${AIRFLOW_PASSWORD}")
        i += 1
        continue

    aus.append(z)

    # direkt nach container_name den Host-Modus setzen
    if z.strip().startswith("container_name:"):
        aus.append("    network_mode: host")
    i += 1

open(ziel, "w", encoding="utf-8").write("\n".join(aus).rstrip() + "\n")
print(f"{ziel} geschrieben ({len(aus)} Zeilen)")
