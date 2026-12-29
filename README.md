# BAP: Cash Analytics and Treasury (CAT)

Business analytics project for bank cash demand forecasting, cash order optimisation and regulatory compliance.

## Data pipeline

An Airflow pipeline that ingests, pseudonymises, cleans, joins and checks daily branch cash data, then publishes a feed for forecasting and dashboards. **It runs on synthetic data only.**

```bash
docker build -t cat-pipeline .
docker run --rm -e CAT_ENV=demo cat-pipeline
```

| Topic | Where |
|---|---|
| Design, orchestration, lineage, how to run | [docs/data_pipeline.md](docs/data_pipeline.md) |
| Sources and output fields | [docs/data_dictionary.md](docs/data_dictionary.md) |
| Personal data removal | [docs/data_anonymisation_plan.md](docs/data_anonymisation_plan.md) |
| Access, retention, audit log | [docs/data_governance_framework.md](docs/data_governance_framework.md) |
| Ethical AI Charter controls | [docs/ethical_ai_charter.md](docs/ethical_ai_charter.md) |
| Results of a sample run | [docs/sample_run/](docs/sample_run/) |

```text
pipelines/airflow_dags/   nightly DAG
src/data/                 ingestion, anonymisation, cleaning, validation, audit log
src/fairness/             bias detection suite
config/                   settings, access policy, privacy rules, reference data
tests/                    41 tests
```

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
