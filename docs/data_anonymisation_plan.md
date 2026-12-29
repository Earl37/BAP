# Data anonymisation plan

## Aim

Customer data is used only to measure how people use cash and digital channels. The pipeline therefore removes identity first and keeps only what that purpose needs.

## Three levels

| Level | Data | Still personal data? |
|---|---|---|
| 1. Identifiable | Raw customer and transaction extracts, restricted zone, `[90]` days | Yes |
| 2. Pseudonymised | Hashed key, branch, channel, date and amount, `[1]` year | **Yes.** The bank could re-link it with the key |
| 3. Anonymous groups | Published tables; every customer group has at least `[10]` people | No, provided the groups are not broken down further |

## Field rules

[`config/pii_rules.yaml`](../config/pii_rules.yaml) holds one rule for every column, and the [data dictionary](data_dictionary.md#ds3-customer-transaction-behaviour) lists them. A column with no rule stops the run.

## Techniques

1. **Removal.** Names, national ID, phone, email, address, account number and free-text narration are never copied out of the raw zone.
2. **Keyed hashing (HMAC-SHA-256).** M12 calls for hashed customer IDs. A plain hash is weak here: customer numbers are short, so someone could hash every possible number and match them. The secret key prevents that.
3. **Generalisation.** Birth date becomes an age band, account opening date a year, and transaction time a date.
4. **Separation.** Gender and age band go to a restricted table with no customer key, used only for bias tests.
5. **Small-group suppression (k = 10).** Groups with fewer than 10 people are removed (Sweeney, 2002).
6. **Final scan.** Before publication, `scan_pii` searches for forbidden column names and for email, phone and national ID patterns. Any finding blocks publication.

## Key management

- Keys come from environment variables, supplied by Azure Key Vault in production. They are never in Git or the image.
- In production, only the privacy service identity may read the pseudonym key. The demonstration container does not separate this.
- Changing the key breaks the link with older pseudonymised data, so rebuild that history from the source systems when rotating.

## Remaining risks

| Risk | Response |
|---|---|
| Someone with the key re-identifies customers | Key access limited, logged and reviewed quarterly |
| A person is recognised from unusual transactions | Level 2 is closed to marketing, branches and analysts. Opening it for the segmentation model (CAT-27) needs an approved impact assessment |
| Names hidden in a kept text field | No free-text field is kept |
| Successive small changes reveal one person in a group | Review segment releases for differences before sharing them outside the bank |

## Tests

`tests/test_privacy.py` searches every file produced after the raw zone for the synthetic customers' IDs, names, national IDs, phones and emails, and checks the audit log and reports too.
