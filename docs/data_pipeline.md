# CAT data pipeline

The pipeline turns four raw sources into one checked table of daily cash positions for every branch and ATM, ready for the forecasting models and the Power BI dashboards.

> **The data here is synthetic.** `src/data/generate_sample.py` invents every balance, customer and shortage, and plants known faults. The results in [sample_run](sample_run/) show that the pipeline works. They say nothing about the bank.

## Flow

```mermaid
flowchart LR
  subgraph S[1 Data sources]
    A[Branch and ATM cash flows<br/>CSV, daily]
    B[Calendar<br/>CSV, yearly]
    C[Customer transactions and profiles<br/>CSV, daily]
    D[Mobile money activity<br/>JSON, daily]
  end
  S --> I[2 Ingestion<br/>copy new files unchanged] --> G1{Intake check}
  G1 --> P[3 Pseudonymise<br/>remove personal data] --> CL[4 Clean] --> T[5 Transform] --> J[6 Integrate]
  J --> G2{7 Validate, bias check,<br/>PII scan}
  G2 -->|pass| W[(8 Warehouse<br/>and dashboard views)]
  G2 -->|critical failure| X[Stop. Last good table stays live]
```

## Orchestration

[`cat_nightly_pipeline.py`](../pipelines/airflow_dags/cat_nightly_pipeline.py) runs at 01:30 Kampala time for the business day that has just ended.

```mermaid
flowchart LR
  ingest["ingest ×4"] --> validate_intake --> pseudonymise --> clean["clean ×4"] --> transform["transform ×2"] --> integrate
  integrate --> validate_curated --> publish
  integrate --> check_bias --> publish
  integrate --> scan_pii --> publish
  publish --> apply_retention --> close_run
```

| Task | What it does | Runs as |
|---|---|---|
| `ingest` (4 in parallel) | Copies files not yet landed, byte for byte | `svc_ingest` |
| `validate_intake` | Great Expectations: agreed columns present, the day's returns arrived. Also measures raw quality | `svc_quality`, `svc_privacy` |
| `pseudonymise` | Removes direct identifiers and hashes customer IDs with a secret key | `svc_privacy` |
| `clean.*` (4) | Standardises, removes duplicates, repairs and flags | `svc_transform` |
| `transform.*` (2) | Builds cash and customer-behaviour features | `svc_transform` |
| `integrate` | Joins on date and region; stops if the row count changes | `svc_transform` |
| `validate_curated` | Great Expectations: 21 checks on the finished table | `svc_quality` |
| `check_bias` | Representation and area parity | `svc_fairness` |
| `scan_pii` | Looks for personal data in tables awaiting publication | `svc_privacy` |
| `publish` | Swaps in the new warehouse in one step | `svc_transform` |
| `apply_retention` | Deletes files past their retention period | `svc_retention` |
| `close_run` | Verifies the audit log and writes the lineage | |

Ordinary tasks retry twice. Gates do not, because the same data would fail again.

![Airflow run](images/airflow-run.png)

*Two runs on synthetic data. The left run asked for 28 December, for which no returns exist, and the intake check stopped it. The right run processed 30 November and succeeded.*

## Cleaning rules

| Problem | Rule | Flag |
|---|---|---|
| Repeated return | Keep the latest extract for each location and day | |
| Unknown location or unreadable date | Move to `quarantine_cash_flows` for the data owner | `reason` |
| Mixed date formats | Accept only `YYYY-MM-DD` and `DD/MM/YYYY` | |
| One missing figure | Take a balance from the day before or after, or solve it from opening + deposits + deliveries − withdrawals = closing | `filled_from_balance` |
| Wrong unit or sign | Correct the one flow that restores the balance and lies closest to its usual level | `corrected_from_balance` |
| Return never sent | Add the row; estimate from the same weekday in the previous 8 weeks | `estimated` |
| Cash ran out | Lift demand to its usual level, because withdrawals understate it | `is_demand_adjusted` |

## Lineage

Every write records its inputs, row count and SHA-256 checksum in the audit log. `close_run` turns these into [lineage.json](sample_run/lineage.json), so this map comes from a real run.

```mermaid
flowchart LR
  src_cash_flows --> raw_cash_flows --> clean_cash_flows --> feat_cash --> cash_position_candidate
  branches --> clean_cash_flows
  calendar --> clean_calendar --> cash_position_candidate
  calendar --> clean_cash_flows
  src_mobile_money --> raw_mobile_money --> clean_mobile_money --> cash_position_candidate
  src_transactions --> raw_transactions --> transactions_pseudonymised --> clean_transactions --> feat_digital --> cash_position_candidate
  src_customers --> raw_customers --> customers_pseudonymised --> feat_digital
  customers_pseudonymised --> segment_candidate
  clean_transactions --> segment_candidate
  raw_customers --> fairness_demographics
  cash_position_candidate --> fact_cash_position_daily
  segment_candidate -. needs Compliance sign-off .-> segment_cash_behaviour
```

## Run it

```bash
docker build -t cat-pipeline .
docker run --rm -e CAT_ENV=demo cat-pipeline      # synthetic data, no Airflow interface

docker compose up                                 # Airflow at http://localhost:8080
```

In Airflow, trigger `cat_nightly_pipeline` with `run_date` set to `2026-11-30`. The first scheduled run fails at `validate_intake` on purpose, because the synthetic data ends on that date. The admin password is printed in the container log.

Without Docker, on Python 3.12:

```bash
pip install -r requirements-dev.txt
export CAT_ENV=demo
python -m src.data.generate_sample
python -m src.data.run_pipeline --run-date 2026-11-30
pytest
```

Outside demo mode, set `CAT_PSEUDONYM_KEY` and `CAT_AUDIT_KEY`. The pipeline refuses to start without them.

## Limits and next steps

- **Scale.** Ingestion and pseudonymisation handle only new days. Later steps rebuild the full history, which takes seconds here. When volumes grow, limit them to a recent window and move storage to Azure Data Lake; only `src/data/store.py` and `config/datasets.yaml` should need to change.
- **Corrections.** A landed file is never overwritten. A branch corrects a figure by sending the row again in a later file.
- **Calendar.** `config/reference` covers 2026 only. The run stops if the year is missing, so add each new year before it starts.
