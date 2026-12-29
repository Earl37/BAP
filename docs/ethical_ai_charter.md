# Ethical AI Charter: how the pipeline applies it

The principles come from the project's Ethical AI Charter and the governance commitments in M12. This page shows where each one is enforced in code.

| Principle | What the pipeline does | Where |
|---|---|---|
| Human oversight | Repaired and estimated figures are flagged for branch managers. Compliance decides whether flagged segments are published | `repair` column; `config/bias_signoffs.yaml` |
| Privacy by design | Personal data is removed before cleaning starts. A new column with no privacy rule stops the run | `src/data/anonymise.py`; `config/pii_rules.yaml` |
| Financial inclusion | Rural and urban shortages are compared on every run. Demand on days the cash ran out is corrected upwards, so short branches are not taught to need less | `src/fairness/representation.py`; `src/data/transform.py` |
| Responsible marketing | Marketing can read only grouped segments, never the cash table or individuals | `config/access_policy.yaml` |
| Robustness and safety | A critical failure stops the run and the last good table stays live | `src/data/expectations.py` |
| Lawfulness | Approved purposes only; retention is applied every night | `config/access_policy.yaml` |
| Contestability | Any figure can be traced to its source file, run and rule | `docs/sample_run/lineage.json`; audit log |
| Continuous review | Bias results are saved for every run for the quarterly audit | `reports/runs/<date>/bias_report.json` |

Race and ethnicity are neither collected nor used. Region can stand in for ethnicity in Uganda, so forecasts must not use `region` as a direct feature without a fairness review.
