FROM python:3.12-slim

# psycopg = PostgreSQL-Treiber, tzdata = Zeitzonen (Europe/Berlin)
RUN pip install --no-cache-dir "psycopg[binary]==3.3.*" tzdata

WORKDIR /app
COPY producer.py .

# -u = Ausgaben sofort schreiben (sonst erscheinen die Logs verzoegert)
CMD ["python", "-u", "producer.py"]
