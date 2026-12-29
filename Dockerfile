# CAT data pipeline image: Airflow plus the pipeline code and pinned packages.
# Build:              docker build -t cat-pipeline .
# Demo run:           docker run --rm -e CAT_ENV=demo cat-pipeline
# Airflow interface:  docker compose up, then http://localhost:8080
FROM apache/airflow:3.4.1-python3.12

COPY requirements.txt /tmp/requirements.txt
# Pinning Airflow here stops a dependency from quietly replacing it.
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements.txt

WORKDIR /opt/cat
COPY --chown=airflow:0 config ./config
COPY --chown=airflow:0 src ./src
COPY --chown=airflow:0 pipelines ./pipelines
COPY --chown=airflow:0 tests ./tests
COPY --chown=airflow:0 pyproject.toml ./
RUN mkdir -p data logs reports

# No keys are stored in the image. Pass CAT_PSEUDONYM_KEY and CAT_AUDIT_KEY at run time.
ENV CAT_HOME=/opt/cat \
    PYTHONPATH=/opt/cat \
    AIRFLOW__CORE__DAGS_FOLDER=/opt/cat/pipelines/airflow_dags \
    AIRFLOW__CORE__LOAD_EXAMPLES=False \
    GX_ANALYTICS_ENABLED=false

# The base image runs as the unprivileged "airflow" user.
CMD ["bash", "-c", "python -m src.data.generate_sample && python -m src.data.run_pipeline"]
