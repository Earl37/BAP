# Data governance framework

Items in `[brackets]` are placeholders for the bank's policy.

## Roles

| Role | Duty |
|---|---|
| Data owner (see `config/datasets.yaml`) | Approves use, answers for quality, resolves quarantined rows |
| Data analysts | Run the pipeline and act on failed checks |
| Data Protection Officer | Approves new purposes, privacy rules and impact assessments |
| Compliance | Reviews bias results and signs off held segments |
| IT | Manages identities, keys, encryption and backups |
| Internal Audit | Reviews the audit log and access rights every quarter |

## Access control

Access is refused unless [`config/access_policy.yaml`](../config/access_policy.yaml) allows the role, the data zone and the purpose.

| Role | Raw personal data | Pseudonymised | Fairness table | Cleaned data | Published tables |
|---|---|---|---|---|---|
| Privacy service | Read | Write | Write | Read | |
| Transform service | | Read, write | | Read, write | Write |
| Data analyst | | | | Read | Read |
| Branch manager | | | | | Own branch only |
| Treasury | | | | | Read |
| Marketing | | | | | Segments only |
| Compliance | | | Read | | Read |
| Internal Audit | | | | | Read |

**Approved purposes:** cash forecasting, cash optimisation, regulatory compliance, approved marketing, and the supporting purposes of data quality, fairness audit and privacy protection. Any other purpose is refused until the Data Protection Officer approves a change by pull request.

**Limit of this control.** The check runs inside the pipeline code, and the caller states its own role. It cannot stop someone who opens the files directly. In production, Microsoft Entra ID must supply the role from single sign-on, and storage permissions must enforce the same rules.

## Retention

| Data | Period | Action |
|---|---|---|
| Raw customer and transaction extracts | `[90]` days | Deleted by `apply_retention`, each deletion logged |
| Raw cash and mobile money files | `[5]` years | Deleted |
| Cleaned, pseudonymised and fairness tables | `[1]` year | Deleted |
| Published tables | While a model uses them | Reviewed yearly |
| Audit log | `[7]` years | Archived, then deleted by IT |

The proposal set `[5]` years for all raw extracts. This plan shortens the period for identifiable customer data to `[90]` days, because the pipeline does not need it after pseudonymisation. Datasets listed under `legal_holds` are never deleted. Backups and the bank's source systems follow their own schedules.

## Privacy audit log

Every read, write, deletion and refusal adds one line to `logs/privacy_audit.jsonl`:

| Field | Example |
|---|---|
| timestamp, run_id, step | when and which task |
| user, role, purpose | `svc_privacy`, `privacy_protection` |
| action, dataset, classification, outcome | `read`, `raw_customers`, `restricted`, `allowed` |
| rows, columns, inputs, transformation, sha256 | what was touched and how it changed |
| prev_hash, hash | seal linking each line to the one before |

The log holds no customer values. Editing, removing or reordering a line breaks the chain, and `close_run` checks the chain every night. Someone holding the audit key could still rebuild the whole log, so production must also send it to write-once storage.

## Law

The controls support the Data Protection and Privacy Act of Uganda. Compliance should confirm this reading.

| Section | Duty | Control |
|---|---|---|
| 9 | Limits on special personal data, which includes financial information | Impact assessment and lawful basis before real data is loaded |
| 14 | Collect only what is needed | One privacy rule for every column |
| 18 | Keep no longer than necessary; then destroy or de-identify | Nightly retention step |
| 19 | Storage outside Uganda needs equivalent protection or consent | Confirm the Azure region before go-live |
| 20 | Appropriate security measures | Access policy, encryption, audit log |
| 23 | Report a breach to the authority immediately | Breach process below |
| 27 | People can object to decisions made only by a machine | Managers approve every order; Compliance signs off segments |

## Breach process

1. Whoever finds the breach tells the Data Protection Officer at once, and no later than `[24]` hours.
2. IT suspends the role and preserves the audit log.
3. The Data Protection Officer notifies the Personal Data Protection Office immediately.
4. The audit log shows which datasets, columns and row counts were touched.
5. The incident goes to the risk committee, and the policy file is updated by pull request.
