#!/usr/bin/env bash
# Prueft den ganzen Data-Mesh-Lab: laufen die Akteure, kommen Daten an, greifen die
# Regeln und Rechte, ist alles im Katalog sichtbar und aktuell?
# Der Test veraendert keine Daten (verbotene Befehle mit "WHERE false" oder ROLLBACK).
#
# Aufruf auf dem Server:  bash ~/data-mesh-lab/pruefen.sh

cd "$(dirname "$0")" || exit 1
OK=0
FEHLER=0

ok()     { echo "  OK      $1"; OK=$((OK + 1)); }
fehler() { echo "  FEHLER  $1"; FEHLER=$((FEHLER + 1)); }

# erlaubt <Text> <Befehl...>: der Befehl muss gelingen
erlaubt() {
  local text=$1; shift
  if "$@" >/dev/null 2>&1; then ok "$text"; else fehler "$text"; fi
}

# verboten <Text> <erwartete Meldung> <Befehl...>: der Befehl muss mit dieser Meldung scheitern
verboten() {
  local text=$1 muster=$2 ausgabe; shift 2
  if ausgabe=$("$@" 2>&1); then
    fehler "$text (wurde NICHT abgelehnt)"
  elif grep -q "$muster" <<< "$ausgabe"; then
    ok "$text"
  else
    fehler "$text (andere Meldung: $(head -1 <<< "$ausgabe"))"
  fi
}

dc() { docker compose -f "$ORG/docker-compose.yml" "$@"; }
als_admin()    { dc exec -T postgres psql -U "${ORG}_admin" -d "$ORG" -p "$PORT" -v ON_ERROR_STOP=1 -tAc "$1"; }
als_producer() { dc exec -T postgres psql -U "${ORG}_producer" -d "$ORG" -p "$PORT" -v ON_ERROR_STOP=1 -tAc "$1"; }
als_reader() {
  # ueber TCP mit Passwort, so wie OpenMetadata sich verbindet
  dc exec -T -e SQL="$1" postgres sh -c \
    'PGPASSWORD="$READER_PASSWORD" psql -h localhost -p '"$PORT"' -U openmetadata_reader -d '"$ORG"' -v ON_ERROR_STOP=1 -tAc "$SQL"'
}
falsches_passwort() {
  dc exec -T postgres sh -c \
    'PGPASSWORD=falsch psql -h localhost -p '"$PORT"' -U '"${ORG}_admin"' -d '"$ORG"' -tAc "SELECT 1"'
}

akteur() {
  ORG=$1; PORT=$2; TAB=$3; UNGUELTIG=$4
  local t="data_products.$TAB"
  echo
  echo "== $ORG (PostgreSQL Port $PORT, Tabelle $t)"
  erlaubt  "PostgreSQL laeuft und ist healthy"            sh -c "docker compose -f $ORG/docker-compose.yml ps postgres --format '{{.Status}}' | grep -q healthy"
  erlaubt  "Producer laeuft"                              sh -c "docker compose -f $ORG/docker-compose.yml ps producer --format '{{.Status}}' | grep -q '^Up'"
  erlaubt  "Producer hat in den letzten 3 Minuten geschrieben" sh -c "docker compose -f $ORG/docker-compose.yml logs --since 3m producer | grep -q 'UTC:'"
  erlaubt  "Lese-Benutzer liest mit Passwort"             als_reader "SELECT count(*) FROM $t"
  verboten "Lese-Benutzer darf nicht loeschen"            "permission denied" als_reader "DELETE FROM $t WHERE false"
  verboten "Producer darf nicht loeschen"                 "permission denied" als_producer "DELETE FROM $t WHERE false"
  verboten "falsches Passwort wird abgelehnt"             "password authentication failed" falsches_passwort
  verboten "unbekannter Stadtteil wird abgelehnt"         "violates check constraint" als_admin "$UNGUELTIG"
  printf -v "ZAHL_$ORG" '%s' "$(als_admin "SELECT count(*) FROM $t" | tr -d '\r')"
  local zahl="ZAHL_$ORG"
  echo "          (aktuell ${!zahl} Zeilen)"
}

akteur stadtwerke 5433 stromverbrauch \
  "INSERT INTO data_products.stromverbrauch VALUES (now(), 'Paris', 1, 1)"
akteur verkehr 5434 verkehrszaehlung \
  "INSERT INTO data_products.verkehrszaehlung VALUES (now(), 'ZS-99', 'Paris', 1, 0, 0, 30)"
akteur verwaltung 5435 buergeranfragen \
  "INSERT INTO data_products.buergeranfragen VALUES (gen_random_uuid(), now(), 'Abfall', 'Paris', 'offen', NULL)"

# Zusaetzliche Regeln der Verwaltung (Statuswechsel und Rechte auf Spaltenebene)
verboten "Status erledigt -> offen wird abgelehnt (Trigger)" "Unerlaubter Statuswechsel" als_admin \
  "BEGIN; UPDATE data_products.buergeranfragen SET status = 'offen', erledigt_am = NULL WHERE anfrage_id = (SELECT anfrage_id FROM data_products.buergeranfragen WHERE status = 'erledigt' LIMIT 1); ROLLBACK;"
verboten "Status offen -> erledigt (Stufe uebersprungen) wird abgelehnt" "Unerlaubter Statuswechsel" als_admin \
  "BEGIN; UPDATE data_products.buergeranfragen SET status = 'erledigt', erledigt_am = now() WHERE anfrage_id = (SELECT anfrage_id FROM data_products.buergeranfragen WHERE status = 'offen' LIMIT 1); ROLLBACK;"
verboten "erledigt ohne Datum wird abgelehnt" "violates check constraint" als_admin \
  "INSERT INTO data_products.buergeranfragen VALUES (gen_random_uuid(), now(), 'Abfall', 'Westend', 'erledigt', NULL)"
verboten "Producer darf die Kategorie nicht aendern" "permission denied" als_producer \
  "UPDATE data_products.buergeranfragen SET kategorie = 'Sonstiges' WHERE false"

# --- Katalog ------------------------------------------------------------------
echo
echo "== OpenMetadata (Katalog)"
export ZAHL_stadtwerke ZAHL_verkehr ZAHL_verwaltung
rm -f /tmp/pruefen_katalog.txt
python3 - <<'EOF'
import base64, json, os, sys, time, urllib.parse, urllib.request
from pathlib import Path

env = {}
for zeile in Path("openmetadata/.env").read_text().splitlines():
    if "=" in zeile and not zeile.startswith("#"):
        k, v = zeile.split("=", 1)
        env[k] = v

def api(methode, pfad, daten=None, token=None):
    kopf = {"Content-Type": "application/json"}
    if token:
        kopf["Authorization"] = "Bearer " + token
    anfrage = urllib.request.Request("http://localhost:8585/api/v1" + pfad, method=methode,
                                     data=json.dumps(daten).encode() if daten else None, headers=kopf)
    with urllib.request.urlopen(anfrage, timeout=30) as antwort:
        return json.loads(antwort.read() or b"{}")

fehler = ok = 0
def pruefe(text, bedingung, info=""):
    global fehler, ok
    if bedingung:
        ok += 1; print(f"  OK      {text}" + (f" ({info})" if info else ""))
    else:
        fehler += 1; print(f"  FEHLER  {text}" + (f" ({info})" if info else ""))

version = api("GET", "/system/version").get("version")
pruefe("Server antwortet", version is not None, f"Version {version}")
token = api("POST", "/users/login", {"email": "admin@open-metadata.org",
            "password": base64.b64encode(env["OM_ADMIN_PASSWORD"].encode()).decode()})["accessToken"]

PRODUKTE = {"stadtwerke": "stromverbrauch", "verkehr": "verkehrszaehlung", "verwaltung": "buergeranfragen"}
jetzt = time.time() * 1000
for org, produkt in PRODUKTE.items():
    fqn = f"{org}_postgres.{org}.data_products.{produkt}"
    for typ in ("metadaten", "profiler"):
        p = api("GET", f"/services/ingestionPipelines/name/{org}_postgres.{org}_{typ}?fields=pipelineStatuses", token=token)
        s = p.get("pipelineStatuses") or {}
        s = s[-1] if isinstance(s, list) and s else (s if isinstance(s, dict) else {})
        pruefe(f"{org}: Pipeline {typ} geplant und zuletzt erfolgreich",
               p.get("deployed") and s.get("pipelineState") == "success",
               f"{p['airflowConfig']['scheduleInterval']}, {s.get('pipelineState')}")
    t = api("GET", f"/tables/name/{urllib.parse.quote(fqn)}?fields=columns,tags,domains,owners,dataProducts", token=token)
    pruefe(f"{org}: Tabelle beschrieben, alle Spalten dokumentiert",
           bool(t.get("description")) and all(c.get("description") for c in t["columns"]))
    pruefe(f"{org}: Domaene, Owner, Datenprodukt und Klassifikation gesetzt",
           t.get("domains") and t.get("owners") and t.get("dataProducts") and t.get("tags"),
           f"{[d['name'] for d in t.get('domains', [])]}, {[o['name'] for o in t.get('owners', [])]}, "
           f"{[x['tagFQN'] for x in t.get('tags', [])]}")
    ports = api("GET", f"/dataProducts/name/{produkt}/outputPorts", token=token).get("data", [])
    pruefe(f"{org}: Datenprodukt hat die Tabelle als Output-Port", fqn in [x.get("fullyQualifiedName") for x in ports])
    profil = api("GET", f"/tables/{urllib.parse.quote(fqn)}/tableProfile/latest", token=token)
    profil = profil.get("profile") or profil
    katalog, echt = profil.get("rowCount") or 0, int(os.environ[f"ZAHL_{org}"])
    alter_min = (jetzt - profil.get("timestamp", 0)) / 60000
    pruefe(f"{org}: Profil aktuell (Zeilenzahl im Katalog nah an der Datenbank)",
           alter_min < 30 and abs(echt - katalog) <= 0.05 * echt,
           f"Katalog {int(katalog)}, Datenbank {echt}, Profil vor {alter_min:.0f} min")

treffer = api("GET", "/search/query?q=Stadtteil&index=table_search_index&size=10", token=token)["hits"]["hits"]
namen = sorted(h["_source"]["name"] for h in treffer)
pruefe("Suche 'Stadtteil' findet alle drei Datenprodukte", len(set(namen) & set(PRODUKTE.values())) == 3, ", ".join(namen))

Path("/tmp/pruefen_katalog.txt").write_text(f"{ok} {fehler}\n")
EOF
read -r KAT_OK KAT_FEHLER < /tmp/pruefen_katalog.txt 2>/dev/null || { KAT_OK=0; KAT_FEHLER=1; }
OK=$((OK + KAT_OK)); FEHLER=$((FEHLER + KAT_FEHLER))

echo
echo "Ergebnis: $OK OK, $FEHLER FEHLER"
[ "$FEHLER" -eq 0 ]
