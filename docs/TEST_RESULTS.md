# Test results (22 December 2026)

The tests, rule check and index figures come from a fresh installation of the project on Linux with PostgreSQL 16 and MongoDB 8.0.
The model figures are the ones saved in `models/`.

## Automated tests: 155 passed, 0 failed

| File | Covers | Passed |
|---|---|---|
| `test_api.py` | Login, roles, alerts, statistics, transfers | 35 |
| `test_customers.py` | Admin-only sign-up, freezing, password reset and change | 42 |
| `test_security.py` | Database roles, row-level security, triggers | 31 |
| `test_database.py` | Transfer commit and rollback, rules | 19 |
| `test_mongo.py` | Detection logs and synchronisation | 16 |
| `test_ml.py` | Features, live scoring, model alert, email, same scores as the ML libraries, working while Windows blocks them | 7 |
| `test_ui.py` | React app in Chrome, including a phone-sized screen | 5 |

## Proposal targets

| Target | Result |
|---|---|
| Isolation Forest finds at least 70% of injected fraud | Met: 77.5% |
| Alert appears within 2 seconds | Met: alert, scores, log and email within 2 s |
| Dashboard loads in under 3 seconds | Met: 0.11 s on the test computer |
| Indexes make key queries at least 50% faster on 100,000+ rows | Met: 94% to 98% on the transaction queries |

**Rules against the 100 labelled fraud cases** (some raise more than one rule): R1 50/50, R2 25/25, R3 25/25, R4 25/25. 0 missed, 0 false.

## Models

**Project data** (synthetic, 30,733 test transactions, 40 fraud)

| Model | Precision | Recall | F1 |
|---|---|---|---|
| Isolation Forest | 0.049 | 0.775 | 0.091 |
| Random Forest | 1.000 | 0.950 | 0.974 |
| XGBoost | 0.603 | 0.875 | 0.714 |

**Kaggle credit card data** (real, duplicates removed, 85,118 test transactions, 142 fraud)

| Model | Precision | Recall | F1 |
|---|---|---|---|
| Isolation Forest | 0.060 | 0.739 | 0.112 |
| Random Forest | 0.963 | 0.732 | 0.832 |
| XGBoost | 0.956 | 0.761 | 0.847 |

The project data is generated again by `seed.py`, so its results change slightly from run to run. The Kaggle models are only
a benchmark: that data has different columns, so they do not score FinGuard transactions.

## With the ML libraries blocked

Windows blocks some compiled Python libraries on some computers. This was simulated by refusing to load NumPy, pandas, SciPy,
scikit-learn, XGBoost and all optional compiled files. The models, the web app and the tests worked. Two tests need the blocked files themselves:
the comparison with the ML libraries is skipped, and the browser test needs `greenlet`, so it ran with that one file allowed. The pure Python scores gave
exactly the results in the tables above for the project data.

## Limits

- Isolation Forest raises many false alarms (607 in the project test set) and found none of the new-city cases (rule R3).
- The synthetic fraud was generated to match the four rules. The perfect rule result and the high Random Forest result therefore do not predict performance on real fraud.
- The Docker containers were not started, because the images could not be downloaded on the test computer. `docker-compose.yml` was
  validated, and its settings were tested against local password-protected servers. MongoDB 7 and Windows were not tested.
