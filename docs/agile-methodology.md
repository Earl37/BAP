# Agile methodology

This page sets out how the Cash Analytics and Treasury (CAT) project applies agile delivery. It is taken from Section 4 of the 6802 Business Analytics Project Report.

## Approach

The project runs Scrum with a Kanban board (Schwaber & Sutherland, 2020; Beck et al., 2001). The Head of Treasury is product owner.

- **Iterative sprints:** twelve 3-week sprints, each ending in a working increment.
- **Continuous feedback:** sprint reviews with Treasury and branch managers, plus pilot feedback and override logs.
- **Adaptation:** retrospectives each sprint, a backlog re-ranked after the Sprint 3 diagnosis, and regulatory limits kept in `config/regulatory_rules.yaml` so a rule change is a small ticket.

This delivers value early: data by Sprint 2, diagnosis by Sprint 3, forecasts by Sprint 5 and order recommendations by Sprint 7. The bank can re-prioritise at any review without losing work.

## Definition of Done

A ticket is done when a reviewed pull request from `feature/CAT-xx-*` into `develop` (Git Flow; Driessen, 2010) is merged, CI is green, tests and documentation are updated, and the fairness check passes for any model change.

## Sprint plan

| Sprint | Goal | Tickets | Deliverable |
|---|---|---|---|
| 1–2 | Repository, CI, Azure base, nightly pipeline | CAT-01–07 | D10, D6, D2 |
| 3 | Diagnosis and KPI baseline | CAT-08–10 | D1 |
| 4–5 | Features, baselines, best model, model card | CAT-11–16 | D3, D9 |
| 6–7 | Optimiser, compliance checks, API on AKS | CAT-17–21 | D4, D5, D6 |
| 8 | Fairness tests, SHAP, dashboards | CAT-22–24 | D9, D7 |
| 9 | Three-branch pilot; drift monitoring | CAT-25–26 | D10, D3 |
| 10–11 | Segmentation, audit, user guides | CAT-27–31 | D8, D7, D9 |
| 12 | Release v1.0.0; impact estimate | CAT-32–33 | D10, D1 |

Delivery runs in four gated phases, each signed off by the Steering Committee and EXCOM: prepare and diagnose (Sprints 1–3), build (4–8), pilot (9–11) and rollout (12).

## Kanban board

The [GitHub Project board](https://github.com/Earl37/BAP/projects) tracks the work. It has five columns with WIP limits:

| Backlog | Sprint to do | In progress (WIP 3) | In review (WIP 2) | Done |
|---|---|---|---|---|

Each sprint is a GitHub milestone (Sprint 1 to Sprint 12, three weeks each). Each issue carries an `epic:` label and a `deliverable:` label and names the repository folder it changes. [`project-management/tickets.csv`](../project-management/tickets.csv) holds the backlog and [`project-management/create_board.sh`](../project-management/create_board.sh) builds the board from it.

![GitHub Project board (Kanban), mid-Sprint 3](images/kanban-board.png)

*Figure: GitHub Project board (Kanban), mid-Sprint 3 (planned view from the report).*

## Product backlog

| Ticket | Title | Epic | Sprint | Deliverable | Repository path |
|---|---|---|---|---|---|
| CAT-01 | Create repo with 6801 structure, branch protection, Git Flow | Foundations | 1 | D10 | `/`, `.github/` |
| CAT-02 | CI workflow: lint and pytest on every PR | Foundations | 1 | D10 | `.github/workflows/ci.yml` |
| CAT-03 | Data access agreement and data dictionary v0 | Data | 1 | D2 | `docs/data_dictionary.md` |
| CAT-04 | Azure base resources as code | Foundations | 1 | D6 | `infra/terraform/` |
| CAT-05 | Nightly ingest DAG for branch and ATM data | Data | 2 | D2 | `pipelines/airflow_dags/` |
| CAT-06 | Validation and anonymisation step | Data | 2 | D2 | `src/data/` |
| CAT-07 | DVC remote on Azure Data Lake | Data | 2 | D2 | `dvc.yaml` |
| CAT-08 | Exploratory analysis of cash demand | Diagnosis | 3 | D1 | `notebooks/01_exploration.ipynb` |
| CAT-09 | Forecast error diagnosis vs. digital payment share | Diagnosis | 3 | D1 | `notebooks/02_accuracy_diagnosis.ipynb` |
| CAT-10 | Diagnosis report and KPI baseline for Treasury | Diagnosis | 3 | D1 | `reports/` |
| CAT-11 | Calendar and behaviour features | Forecasting | 4 | D3 | `src/features/` |
| CAT-12 | Seasonal naive, ETS and ARIMA baselines | Forecasting | 4 | D3 | `src/models/forecasting/` |
| CAT-13 | Rolling-origin backtest harness (MAE, RMSE, MAPE) | Forecasting | 4 | D3 | `src/models/forecasting/` `tests/` |
| CAT-14 | Gradient boosting and clustered global models | Forecasting | 5 | D3 | `src/models/forecasting/` |
| CAT-15 | MLflow tracking and model registry | Forecasting | 5 | D3 | `models/` |
| CAT-16 | Forecasting model card v1 | Responsible AI | 5 | D9 | `reports/model_cards/` |
| CAT-17 | Cash order optimiser with shortage-risk limit | Optimisation | 6 | D4 | `src/optimisation/` |
| CAT-18 | Reserve and LCR checks and alerts | Compliance | 6 | D5 | `config/regulatory_rules.yaml` `src/compliance/` |
| CAT-19 | Alerts and what-if scenarios | Optimisation | 7 | D4 | `src/decision_support/` |
| CAT-20 | Forecast and recommendation API | Deployment | 7 | D6 | `src/api/` |
| CAT-21 | Docker image and deploy to AKS | Deployment | 7 | D6 | `Dockerfile` `.github/workflows/cd.yml` `deploy/k8s/` |
| CAT-22 | Fairness tests (four-fifths rule, error parity) | Responsible AI | 8 | D9 | `src/fairness/` |
| CAT-23 | SHAP explanations in API and dashboards | Responsible AI | 8 | D9 | `src/fairness/` `src/api/` |
| CAT-24 | Treasury and branch dashboards | Dashboards | 8 | D7 | `dashboards/` |
| CAT-25 | Pilot in 3 branches (urban, semi-urban, rural) alongside current method | Rollout | 9 | D10 | `reports/` |
| CAT-26 | Drift monitoring and retraining trigger | Forecasting | 9 | D3 | `pipelines/airflow_dags/` `src/models/` |
| CAT-27 | Customer segmentation model | Segmentation | 10 | D8 | `notebooks/03_segmentation.ipynb` `src/models/segmentation/` |
| CAT-28 | Marketing dashboard and segment profiles | Segmentation | 10 | D7 | `dashboards/` |
| CAT-29 | Compliance and executive dashboards | Dashboards | 11 | D7 | `dashboards/` |
| CAT-30 | Model validation and fairness audit report | Responsible AI | 11 | D9 | `reports/` |
| CAT-31 | User guides for each role | Rollout | 11 | D10 | `docs/` |
| CAT-32 | Release v1.0.0 to all branches | Rollout | 12 | D10 | `CHANGELOG.md` |
| CAT-33 | Profitability impact estimate and write-up | Rollout | 12 | D1 | `reports/` |

## References

Beck, K., Beedle, M., van Bennekum, A., Cockburn, A., Cunningham, W., Fowler, M., Grenning, J., Highsmith, J., Hunt, A., Jeffries, R., Kern, J., Marick, B., Martin, R. C., Mellor, S., Schwaber, K., Sutherland, J., & Thomas, D. (2001). *Manifesto for agile software development*. https://agilemanifesto.org/

Driessen, V. (2010, January 5). *A successful Git branching model*. nvie.com. https://nvie.com/posts/a-successful-git-branching-model/

Schwaber, K., & Sutherland, J. (2020). *The Scrum guide*. https://scrumguides.org/
