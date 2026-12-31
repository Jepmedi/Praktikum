-- Laeuft nach dem Init-Skript des OpenMetadata-Images (alphabetische Reihenfolge)
-- und ersetzt die bekannten Standard-Passwoerter durch die Werte aus .env.
\getenv om_pw OM_DB_PASSWORD
\getenv af_pw AIRFLOW_DB_PASSWORD
ALTER USER openmetadata_user WITH PASSWORD :'om_pw';
ALTER USER airflow_user WITH PASSWORD :'af_pw';
