# Praktikum – Monitoring von ClickHouse mit Grafana

Dieser Branch enthält das Demo-Video **`sla-metriques.mp4`**. Es zeigt das Grafana-Dashboard, mit dem die ClickHouse-Datenbank überwacht wird, während ein Python-Skript Last erzeugt.

Den Code des Labs (Docker Compose, Prometheus-Konfiguration, Lastgenerator) gibt es im Branch **`main`**.

## Aufbau

```
load_generator.py ──Anfragen──▶ ClickHouse ──/metrics:9363──┐
                                                            ├──▶ Prometheus (9090) ──▶ Grafana (3000)
             cAdvisor (8080): CPU/RAM der Container ────────┘
```

- **ClickHouse 25.8**: spaltenorientierte Datenbank, die überwacht wird
- **Prometheus 3.4**: sammelt alle 15 Sekunden die Metriken von ClickHouse und cAdvisor
- **cAdvisor 0.55**: misst CPU- und Speicherverbrauch jedes Docker-Containers
- **Grafana 12**: stellt die Metriken im Dashboard dar
- **`load_generator.py`**: schreibt in einem festen Intervall Daten in ClickHouse (Optionen `--interval`, `--duration`, `--rows`)

Das Lab läuft auf dem Linux-Server der THM, Zugriff über VS Code Remote-SSH.

## Die Graphen im Dashboard

Alle Screenshots stammen vom 11.12.2026 zwischen 12:50 und 12:55 Uhr (Zeitraum „Last 5 minutes“, Auto-Refresh 5 s).

### Last und Ressourcen

#### Requests/s
`rate(ClickHouseProfileEvents_Query[1m])`

Anzahl der Anfragen pro Sekunde (Durchsatz). Ein `INSERT` mit 1000 Zeilen zählt als **eine** Anfrage. Der Wert steigt, wenn das Intervall des Lastgenerators kleiner wird.

![Requests pro Sekunde](screenshots/requests-per-second.png)

*Bis 12:54:45 kommen keine Anfragen an (0 req/s). Danach steigt der Durchsatz für etwa 45 Sekunden auf rund 0,45 Anfragen pro Sekunde und fällt anschließend wieder auf 0.*

#### CPU in %
`rate(container_cpu_usage_seconds_total{name="mon-lab-clickhouse-clickhouse-1"}[1m]) * 100`

CPU-Auslastung des ClickHouse-Containers. 100 % entsprechen **einem** voll ausgelasteten Kern (der Server hat 34 Kerne). Steigt vor allem bei vielen Zeilen pro Anfrage.

![CPU in Prozent](screenshots/cpu.png)

*Die Auslastung schwankt zwischen 25 und 31 %, also etwa ein Viertel eines Kerns. Auch ohne Anfragen arbeitet ClickHouse im Hintergrund (Zusammenführen von Datenteilen, Schreiben der System-Logs).*

#### RAM
`container_memory_working_set_bytes{name="mon-lab-clickhouse-clickhouse-1"}`

Arbeitsspeicher des ClickHouse-Containers.

![RAM-Verbrauch](screenshots/ram.png)

*Der Verbrauch liegt zwischen 1,38 und 1,50 GiB und steigt leicht an. Der Wert enthält auch Speicher, den ClickHouse in Reserve hält, und den Datei-Cache von Linux (siehe Beobachtungen).*

### SLA-Metriken

#### Status (UP / DOWN)
`up{job="clickhouse"}`

Zeigt, ob Prometheus ClickHouse erreichen kann: `1` wird als **UP** (grün) angezeigt, `0` als **DOWN** (rot).

![Status](screenshots/status.png)

#### Verfügbarkeit in %
`avg_over_time(up{job="clickhouse"}[$__range]) * 100`

Anteil der Zeit im gewählten Zeitraum, in der ClickHouse erreichbar war. Ziel: ≥ 99,9 %.

![Verfügbarkeit](screenshots/verfuegbarkeit.png)

*100,000 %: ClickHouse war im gesamten Zeitraum erreichbar.*

#### Fehlerrate in %
`sum(rate(ClickHouseProfileEvents_FailedQuery[5m])) / sum(rate(ClickHouseProfileEvents_Query[5m])) * 100`

Anteil der fehlgeschlagenen Anfragen in den letzten 5 Minuten.

![Fehlerrate](screenshots/fehlerrate.png)

*100 % während eines **absichtlichen Fehlertests**: Es wurden 20 ungültige Anfragen gesendet (`SELECT * FROM table_inexistante`, eine Tabelle, die nicht existiert). Alle Anfragen im Zeitfenster sind fehlgeschlagen, das Panel erkennt die Fehler also korrekt. Im Normalbetrieb mit dem Lastgenerator liegt die Fehlerrate bei 0 %.*

#### Latenz (ms)
`rate(ClickHouseProfileEvents_SelectQueryTimeMicroseconds[5m]) / rate(ClickHouseProfileEvents_SelectQuery[5m]) / 1000` (und dasselbe mit `Insert…`)

Durchschnittliche Dauer einer `SELECT`- bzw. `INSERT`-Anfrage.

![Latenz](screenshots/latenz.png)

*Im Zeitraum des Screenshots gibt es keine Werte: Es liefen keine erfolgreichen `SELECT`- oder `INSERT`-Anfragen, aus denen eine Durchschnittsdauer berechnet werden kann.*

#### Uptime
`ClickHouseAsyncMetrics_Uptime`

Zeit seit dem letzten Start von ClickHouse.

![Uptime](screenshots/uptime.png)

*1,24 Stunden seit dem letzten Neustart; die Kurve steigt gleichmäßig an.*

## Beobachtungen

- **Durchsatz vs. Last:** `--interval` verändert die Requests/s, `--rows` verändert vor allem CPU und RAM.
- **Speicher bleibt nach dem Test hoch:** Das ist kein Speicherleck. Der Allokator *jemalloc* behält freigegebenen Speicher zur Wiederverwendung, und Linux hält kürzlich geschriebene Dateien im Cache. Die tatsächlich von ClickHouse genutzte Menge zeigt `ClickHouseMetrics_MemoryTracking`.
- **Grenzen:** ClickHouse liefert an Prometheus nur **Durchschnittswerte** der Latenz, keine Perzentile (p95/p99). Dafür müsste die Tabelle `system.query_log` direkt aus Grafana abgefragt werden (nächster Schritt).
