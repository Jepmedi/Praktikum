-- 1. Schema fuer die Datenprodukte
CREATE SCHEMA IF NOT EXISTS data_products;

-- 2. Tabelle des Datenprodukts "stromverbrauch"
CREATE TABLE IF NOT EXISTS data_products.stromverbrauch (
    messzeitpunkt   TIMESTAMPTZ   NOT NULL,
    stadtteil       TEXT          NOT NULL CHECK (stadtteil IN ('Altstadt', 'Nordviertel', 'Suedstadt', 'Westend', 'Industriegebiet', 'Neubaugebiet')),
    verbrauch_kwh   NUMERIC(10,2) NOT NULL CHECK (verbrauch_kwh >= 0),
    anzahl_zaehler  INTEGER       NOT NULL CHECK (anzahl_zaehler > 0),
    PRIMARY KEY (messzeitpunkt, stadtteil)
);

-- 3. Beschreibungen (werden von OpenMetadata uebernommen)
COMMENT ON TABLE  data_products.stromverbrauch IS 'Aggregierter Stromverbrauch pro Stadtteil, jede Minute aktualisiert (Stadtwerke Musterstadt)';
COMMENT ON COLUMN data_products.stromverbrauch.messzeitpunkt  IS 'Zeitpunkt der Messung';
COMMENT ON COLUMN data_products.stromverbrauch.stadtteil      IS 'Stadtteil der Messung';
COMMENT ON COLUMN data_products.stromverbrauch.verbrauch_kwh  IS 'Verbrauch in kWh im Messintervall';
COMMENT ON COLUMN data_products.stromverbrauch.anzahl_zaehler IS 'Anzahl der aggregierten Stromzaehler';

-- 4. Read-only-Benutzer fuer OpenMetadata
\getenv reader_pw READER_PASSWORD
CREATE ROLE openmetadata_reader WITH LOGIN PASSWORD :'reader_pw';
GRANT CONNECT ON DATABASE stadtwerke TO openmetadata_reader;
GRANT USAGE ON SCHEMA data_products TO openmetadata_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA data_products TO openmetadata_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA data_products GRANT SELECT ON TABLES TO openmetadata_reader;

-- 5. Schreib-Benutzer fuer den Producer (nur Lesen und Einfuegen)
\getenv producer_pw PRODUCER_PASSWORD
CREATE ROLE stadtwerke_producer WITH LOGIN PASSWORD :'producer_pw';
GRANT CONNECT ON DATABASE stadtwerke TO stadtwerke_producer;
GRANT USAGE ON SCHEMA data_products TO stadtwerke_producer;
GRANT SELECT, INSERT ON data_products.stromverbrauch TO stadtwerke_producer;

-- Statistiken aktuell halten: ANALYZE nach je 50 geaenderten Zeilen statt nach 10 % der Tabelle.
-- Der Katalog (Profiler) liest die Zeilenzahl aus diesen Statistiken.
ALTER TABLE data_products.stromverbrauch SET (autovacuum_analyze_scale_factor = 0, autovacuum_analyze_threshold = 50);
