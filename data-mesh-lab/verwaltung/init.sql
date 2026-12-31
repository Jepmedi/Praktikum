-- 1. Schema fuer die Datenprodukte
CREATE SCHEMA IF NOT EXISTS data_products;

-- 2. Tabelle des Datenprodukts "buergeranfragen"
--    Bewusst OHNE personenbezogene Daten (kein Name, keine Adresse, kein Kontakt).
CREATE TABLE IF NOT EXISTS data_products.buergeranfragen (
    anfrage_id    UUID         PRIMARY KEY,
    eingangszeit  TIMESTAMPTZ  NOT NULL,
    kategorie     TEXT         NOT NULL CHECK (kategorie IN ('Strassenschaden', 'Abfall', 'Beleuchtung', 'Laerm', 'Gruenflaechen', 'Sonstiges')),
    stadtteil     TEXT         NOT NULL CHECK (stadtteil IN ('Altstadt', 'Nordviertel', 'Suedstadt', 'Westend', 'Industriegebiet', 'Neubaugebiet')),
    status        TEXT         NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'in_bearbeitung', 'erledigt')),
    erledigt_am   TIMESTAMPTZ,
    -- erledigt_am ist genau dann gesetzt, wenn der Status "erledigt" ist
    CONSTRAINT erledigt_am_passt_zum_status CHECK ((status = 'erledigt') = (erledigt_am IS NOT NULL)),
    -- eine Anfrage kann nicht vor ihrem Eingang erledigt werden
    CONSTRAINT erledigt_nach_eingang CHECK (erledigt_am IS NULL OR erledigt_am >= eingangszeit)
);

-- 3. Nur erlaubte Statuswechsel: offen -> in_bearbeitung -> erledigt
CREATE OR REPLACE FUNCTION data_products.pruefe_statuswechsel() RETURNS trigger AS $$
BEGIN
    IF NOT (
           OLD.status = NEW.status
        OR (OLD.status = 'offen'          AND NEW.status = 'in_bearbeitung')
        OR (OLD.status = 'in_bearbeitung' AND NEW.status = 'erledigt')
    ) THEN
        RAISE EXCEPTION 'Unerlaubter Statuswechsel: % -> %', OLD.status, NEW.status;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER statuswechsel_pruefen
    BEFORE UPDATE ON data_products.buergeranfragen
    FOR EACH ROW EXECUTE FUNCTION data_products.pruefe_statuswechsel();

-- 4. Beschreibungen (werden von OpenMetadata uebernommen)
COMMENT ON TABLE  data_products.buergeranfragen IS 'Anfragen und Meldungen der Buergerinnen und Buerger mit Kategorie, Stadtteil und Bearbeitungsstatus, ohne personenbezogene Daten (Verwaltung Musterstadt)';
COMMENT ON COLUMN data_products.buergeranfragen.anfrage_id   IS 'Eindeutige Kennung der Anfrage';
COMMENT ON COLUMN data_products.buergeranfragen.eingangszeit IS 'Zeitpunkt des Eingangs';
COMMENT ON COLUMN data_products.buergeranfragen.kategorie    IS 'Strassenschaden, Abfall, Beleuchtung, Laerm, Gruenflaechen oder Sonstiges';
COMMENT ON COLUMN data_products.buergeranfragen.stadtteil    IS 'Betroffener Stadtteil';
COMMENT ON COLUMN data_products.buergeranfragen.status       IS 'offen, in_bearbeitung oder erledigt (nur in dieser Reihenfolge)';
COMMENT ON COLUMN data_products.buergeranfragen.erledigt_am  IS 'Zeitpunkt der Erledigung; nur bei Status erledigt gesetzt';

-- 5. Read-only-Benutzer fuer OpenMetadata
\getenv reader_pw READER_PASSWORD
CREATE ROLE openmetadata_reader WITH LOGIN PASSWORD :'reader_pw';
GRANT CONNECT ON DATABASE verwaltung TO openmetadata_reader;
GRANT USAGE ON SCHEMA data_products TO openmetadata_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA data_products TO openmetadata_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA data_products GRANT SELECT ON TABLES TO openmetadata_reader;

-- 6. Schreib-Benutzer fuer den Producer
--    Einfuegen ja, aendern NUR die Spalten status und erledigt_am, loeschen nein.
\getenv producer_pw PRODUCER_PASSWORD
CREATE ROLE verwaltung_producer WITH LOGIN PASSWORD :'producer_pw';
GRANT CONNECT ON DATABASE verwaltung TO verwaltung_producer;
GRANT USAGE ON SCHEMA data_products TO verwaltung_producer;
GRANT SELECT, INSERT ON data_products.buergeranfragen TO verwaltung_producer;
GRANT UPDATE (status, erledigt_am) ON data_products.buergeranfragen TO verwaltung_producer;

-- Statistiken aktuell halten: ANALYZE nach je 50 geaenderten Zeilen statt nach 10 % der Tabelle.
-- Der Katalog (Profiler) liest die Zeilenzahl aus diesen Statistiken.
ALTER TABLE data_products.buergeranfragen SET (autovacuum_analyze_scale_factor = 0, autovacuum_analyze_threshold = 50);
