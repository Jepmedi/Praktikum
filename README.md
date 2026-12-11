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

### Last und Ressourcen

| Graph | PromQL-Abfrage | Was er zeigt |
|---|---|---|
| **Requests/s** | `rate(ClickHouseProfileEvents_Query[1m])` | Anzahl der Anfragen pro Sekunde (Durchsatz). Steigt, wenn das Intervall des Lastgenerators kleiner wird. Ein `INSERT` mit 1000 Zeilen zählt als **eine** Anfrage. |
| **CPU in %** | `rate(container_cpu_usage_seconds_total{name="mon-lab-clickhouse-clickhouse-1"}[1m]) * 100` | CPU-Auslastung des ClickHouse-Containers. 100 % entsprechen **einem** voll ausgelasteten Kern. Steigt vor allem bei vielen Zeilen pro Anfrage. |
| **RAM** | `container_memory_working_set_bytes{name="mon-lab-clickhouse-clickhouse-1"}` | Arbeitsspeicher des ClickHouse-Containers. |

### SLA-Metriken

| Graph | PromQL-Abfrage | Was er zeigt |
|---|---|---|
| **Verfügbarkeit in %** | `avg_over_time(up{job="clickhouse"}[$__range]) * 100` | Anteil der Zeit im gewählten Zeitraum, in der ClickHouse erreichbar war. Ziel: ≥ 99,9 %. |
| **Fehlerrate in %** | `sum(rate(ClickHouseProfileEvents_FailedQuery[5m])) / sum(rate(ClickHouseProfileEvents_Query[5m])) * 100` | Anteil der fehlgeschlagenen Anfragen. Im Video bei **0 %**, weil der Lastgenerator nur gültige Anfragen sendet. |
| **Latenz (ms)** | `rate(ClickHouseProfileEvents_SelectQueryTimeMicroseconds[5m]) / rate(ClickHouseProfileEvents_SelectQuery[5m]) / 1000` (und dasselbe mit `Insert…`) | Durchschnittliche Dauer einer `SELECT`- bzw. `INSERT`-Anfrage. |

## Beobachtungen

- **Durchsatz vs. Last:** `--interval` verändert die Requests/s, `--rows` verändert vor allem CPU und RAM.
- **Speicher bleibt nach dem Test hoch:** Das ist kein Speicherleck. Der Allokator *jemalloc* behält freigegebenen Speicher zur Wiederverwendung, und Linux hält kürzlich geschriebene Dateien im Cache. Die tatsächlich von ClickHouse genutzte Menge zeigt `ClickHouseMetrics_MemoryTracking`.
- **Grenzen:** ClickHouse liefert an Prometheus nur **Durchschnittswerte** der Latenz, keine Perzentile (p95/p99). Dafür müsste die Tabelle `system.query_log` direkt aus Grafana abgefragt werden (nächster Schritt).
