# BAP: Cash Analytics and Treasury (CAT)

Business analytics project for bank cash demand forecasting, cash order optimisation and regulatory compliance.

## Data pipeline

Turns the branch cash planning workbook into one validated table per branch per day, which feeds the Power BI dashboards and the forecasting work. The workbook is illustrative and is not stored in this repository.

```
sources -> ingest (IDs hashed) -> clean -> transform -> integrate -> validate (gate) -> bias check -> publish
```

![Airflow run of the nightly DAG](docs/images/airflow-dag-run.png)

| Part | Where |
|---|---|
| Airflow DAG | [pipelines/airflow_dags/cat_nightly_pipeline.py](pipelines/airflow_dags/cat_nightly_pipeline.py) |
| Pipeline stages | [src/data/stages.py](src/data/stages.py) |
| Great Expectations suites | [src/data/validation.py](src/data/validation.py), [gx/expectations](gx/expectations) |
| Bias detection suite | [src/fairness/bias_suite.py](src/fairness/bias_suite.py) |
| Anonymisation | [src/data/anonymise.py](src/data/anonymise.py) |
| Access control, audit log, retention | [src/governance](src/governance), [config](config) |
| Data dictionary | [docs/data_dictionary.md](docs/data_dictionary.md) |
| Ethics, privacy and governance | [docs/ethics_privacy_governance.md](docs/ethics_privacy_governance.md) |

### Run it

Try it with the built-in demo workbook, which has planted faults:

```bash
cp .env.example .env                       # then set CAT_HASH_KEY
docker compose run --rm pipeline
```

Run it on the real workbook with Python 3.13. Save the workbook as `data/raw/branch_cash_planning.xlsx` (the `data` folder is never committed):

```bash
pip install -r requirements-dev.txt
export CAT_HASH_KEY=any-string-of-16-or-more
python -m src.pipeline all                 # results in data/gold, checks in gx/uncommitted/data_docs
pytest
```

For the scheduler, run `docker compose run --rm --entrypoint /opt/cat-venv/bin/python airflow -m src.pipeline generate` once to create the demo workbook, then `docker compose up airflow` and open http://localhost:8080. The sign-in details are printed in the log.

## Project management

- **Agile methodology:** [docs/agile-methodology.md](docs/agile-methodology.md) sets out the Scrum approach, sprints, feedback loops, how the plan adapts, the Definition of Done, the sprint plan and the full product backlog.
- **Kanban board:** [CAT delivery board](https://github.com/Earl37/BAP/projects) (GitHub Project, one milestone per sprint, Sprint 1 to Sprint 12).
- **Board source:** [project-management/tickets.csv](project-management/tickets.csv) holds the 33 backlog tickets, and [project-management/create_board.sh](project-management/create_board.sh) builds the labels, milestones, issues and board from it.

### Rebuilding the board

With the [GitHub CLI](https://cli.github.com/) installed and signed in:

```bash
gh auth login
gh auth refresh -s project
bash project-management/create_board.sh Earl37/BAP
```

The script skips anything that already exists, so it is safe to run again. Set `START_DATE=YYYY-MM-DD` before the command to choose when Sprint 1 starts (default: today).
