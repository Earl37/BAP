# Ethics, privacy and governance

Builds on the governance principles in the M12 report. Items marked **proposed** need Compliance or data-owner approval.

## 1. Ethical AI charter

| M12 commitment | How the pipeline enforces it |
|---|---|
| Fairness and inclusion; rural/urban availability of 0.80 or more | `src/fairness/bias_suite.py` runs on every load |
| No bias on race, ethnicity or gender | Race and ethnicity are never collected. Gender is used only in the bias check and never reaches the gold table |
| Branch managers keep the final decision | The output informs orders; nothing is ordered automatically |
| Purpose limitation | Every read declares a purpose; unapproved purposes are refused |
| Accountability | Hash-chained audit log, verified nightly |

## 2. Data anonymisation plan

| Field | Treatment | When |
|---|---|---|
| Name, phone, national ID, account number | Dropped | At ingestion, before anything is stored downstream |
| Customer ID | HMAC-SHA256 with a secret key (`CAT_HASH_KEY`) | At ingestion |
| Date of birth | Replaced with an age band | At ingestion |
| Transaction time | Reduced to a date | At ingestion |
| Narration text | Phone-like numbers redacted | At ingestion |
| Customer rows | Aggregated by branch and month; groups under 10 customers hidden | Transformation |

**Limits.** Keyed hashing is pseudonymisation: anyone holding the key could re-link records, so bronze data is still personal data. Redaction covers phone-like numbers only, not names typed in free text. The branch aggregates in gold are the anonymised product. In production the key belongs in a key vault, held by IT and not by analysts.

## 3. Data governance framework

Access is defined in [`config/access_policy.yaml`](../config/access_policy.yaml) and enforced in `src/governance/store.py`. That control covers code that goes through the store. Production also needs matching file and database permissions, encryption at rest and single sign-on on the cloud platform.

| Role | Raw | Bronze | Silver | Gold |
|---|---|---|---|---|
| Pipeline service | read | read/write | read/write | read/write |
| Data analyst | no | no | read | read |
| Treasury | no | no | no | read |
| Branch manager | no | no | no | own branch |
| Marketing | no | no | segment aggregates only | no |
| Compliance, Internal Audit | no | no | read | read |

Retention is defined in [`config/retention.yaml`](../config/retention.yaml). M12 says it follows bank policy, so these periods are **proposed**:

| Zone | Keep for | Owner |
|---|---|---|
| Raw | 30 days | IT Department |
| Bronze | 90 days | Data Analysts |
| Silver | 3 years | Data Analysts |
| Gold | 7 years | Treasury |
| Audit log | 7 years | Internal Audit |

The nightly job reports what is past its limit. Deletion needs an explicit `--apply`.

## 4. Bias detection suite

Ratios below 0.80 (the four-fifths rule) are flagged to Compliance. Flags do not stop the load, because withholding rural data would make rural service worse. Results: [`reports/bias_report.json`](../reports/bias_report.json).

The demo data was built with a rural gap to prove the check catches one. The numbers are not evidence about the bank. The gender and age reference shares are placeholders for the bank's customer register.

## 5. Privacy audit logging

Every read, write, anonymisation, validation, publish and refused access is one JSON line: time, run, actor, role, action, dataset, purpose, status, rows. Each entry carries the hash of the one before it, so an edited or removed entry breaks the chain. Cutting entries off the end is not detectable from the file alone, so production should copy the latest hash to write-once storage. Sample: [`reports/privacy_audit_sample.jsonl`](../reports/privacy_audit_sample.jsonl).
