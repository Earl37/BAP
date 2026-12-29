# Two images from one file:
#   docker build --target pipeline -t cat-pipeline .   run once on a demo workbook, no scheduler
#   docker build --target airflow  -t cat-airflow  .   the same code with the nightly Airflow DAG

# ---- pipeline -----------------------------------------------------------------
FROM python:3.13-slim AS pipeline
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 GX_ANALYTICS_ENABLED=false \
    CAT_DATA_DIR=/opt/cat/data CAT_GX_DIR=/opt/cat/data
WORKDIR /opt/cat
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config/ config/
COPY src/ src/
RUN useradd --create-home --uid 10001 cat && mkdir data && chown cat:cat data
USER cat
# CAT_HASH_KEY must be supplied at run time. It is never baked into the image.
ENTRYPOINT ["python", "-m", "src.pipeline"]
CMD ["all", "--generate"]

# ---- airflow ------------------------------------------------------------------
FROM apache/airflow:3.1.5-python3.13 AS airflow
USER root
RUN mkdir -p /opt/cat/data /opt/cat-venv && chown -R airflow:root /opt/cat /opt/cat-venv
USER airflow
WORKDIR /opt/cat
# Own virtual environment, so pandas and Great Expectations cannot clash with Airflow's pins.
COPY requirements.txt .
RUN python -m venv /opt/cat-venv && /opt/cat-venv/bin/pip install --no-cache-dir -r requirements.txt
COPY config/ config/
COPY src/ src/
COPY pipelines/airflow_dags/ /opt/airflow/dags/
ENV CAT_HOME=/opt/cat CAT_PYTHON=/opt/cat-venv/bin/python GX_ANALYTICS_ENABLED=false \
    CAT_DATA_DIR=/opt/cat/data CAT_GX_DIR=/opt/cat/data AIRFLOW__CORE__LOAD_EXAMPLES=false
CMD ["standalone"]
