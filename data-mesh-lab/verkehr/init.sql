-- 1. Schema fuer die Datenprodukte
CREATE SCHEMA IF NOT EXISTS data_products;

-- 2. Tabelle des Datenprodukts "verkehrszaehlung"
CREATE TABLE IF NOT EXISTS data_products.verkehrszaehlung (
    messzeitpunkt    TIMESTAMPTZ  NOT NULL,
    zaehlstelle_id   TEXT         NOT NULL,
    stadtteil        TEXT         NOT NULL CHECK (stadtteil IN ('Altstadt', 'Nordviertel', 'Suedstadt', 'Westend', 'Industriegebiet', 'Neubaugebiet')),
    anzahl_pkw       INTEGER      NOT NULL CHECK (anzahl_pkw >= 0),
    anzahl_lkw       INTEGER      NOT NULL CHECK (anzahl_lkw >= 0),
    anzahl_fahrrad   INTEGER      NOT NULL CHECK (anzahl_fahrrad >= 0),
    durchschnitt_kmh NUMERIC(5,1)          CHECK (durchschnitt_kmh BETWEEN 0 AND 130),
    PRIMARY KEY (messzeitpunkt, zaehlstelle_id)
);

-- 3. Beschreibungen (werden von OpenMetadata uebernommen)
COMMENT ON TABLE  data_products.verkehrszaehlung IS 'Fahrzeugzaehlung an 8 Zaehlstellen, getrennt nach Fahrzeugart, jede Minute aktualisiert (Verkehr Musterstadt)';
COMMENT ON COLUMN data_products.verkehrszaehlung.messzeitpunkt    IS 'Ende des Zaehlintervalls';
COMMENT ON COLUMN data_products.verkehrszaehlung.zaehlstelle_id   IS 'Kennung der Zaehlstelle (ZS-01 bis ZS-08)';
COMMENT ON COLUMN data_products.verkehrszaehlung.stadtteil        IS 'Stadtteil der Zaehlstelle';
COMMENT ON COLUMN data_products.verkehrszaehlung.anzahl_pkw       IS 'Anzahl Pkw im Intervall';
COMMENT ON COLUMN data_products.verkehrszaehlung.anzahl_lkw       IS 'Anzahl Lkw im Intervall';
COMMENT ON COLUMN data_products.verkehrszaehlung.anzahl_fahrrad   IS 'Anzahl Fahrraeder im Intervall';
COMMENT ON COLUMN data_products.verkehrszaehlung.durchschnitt_kmh IS 'Mittlere Geschwindigkeit der Kfz in km/h; leer, wenn kein Kfz gezaehlt wurde';

-- 4. Read-only-Benutzer fuer OpenMetadata
\getenv reader_pw READER_PASSWORD
CREATE ROLE openmetadata_reader WITH LOGIN PASSWORD :'reader_pw';
GRANT CONNECT ON DATABASE verkehr TO openmetadata_reader;
GRANT USAGE ON SCHEMA data_products TO openmetadata_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA data_products TO openmetadata_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA data_products GRANT SELECT ON TABLES TO openmetadata_reader;

-- 5. Schreib-Benutzer fuer den Producer (nur Lesen und Einfuegen)
\getenv producer_pw PRODUCER_PASSWORD
CREATE ROLE verkehr_producer WITH LOGIN PASSWORD :'producer_pw';
GRANT CONNECT ON DATABASE verkehr TO verkehr_producer;
GRANT USAGE ON SCHEMA data_products TO verkehr_producer;
GRANT SELECT, INSERT ON data_products.verkehrszaehlung TO verkehr_producer;

-- Statistiken aktuell halten: ANALYZE nach je 50 geaenderten Zeilen statt nach 10 % der Tabelle.
-- Der Katalog (Profiler) liest die Zeilenzahl aus diesen Statistiken.
ALTER TABLE data_products.verkehrszaehlung SET (autovacuum_analyze_scale_factor = 0, autovacuum_analyze_threshold = 50);
