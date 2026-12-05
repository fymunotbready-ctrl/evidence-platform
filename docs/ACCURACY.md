# Accuracy

## Held-out baseline (before Phase 2 improvements)

- Held-out cases: 50
- Frozen split: `bench/heldout_cases.py`
- Held-out SHA-256: `ccd654d00246e2831cd7ea00d08670340626d04ca56e9d90e19b4f19193a38dc`
- Baseline command: `python3 -m bench.run_bench --set heldout`

| Measure | Value |
|---|---:|
| Questions | 50 |
| Auto-answered correctly | 9 |
| Correct draft, held for review | 7 |
| Wrong draft, held for review | 19 |
| Unsafe auto-answers | 1 |
| Useful output (auto + good draft) | 32% |
| Auto-coverage | 18% |
| False-answer rate | 10.0% |

Category results:

| Category | Cases | Auto | Draft | Miss | Unsafe |
|---|---:|---:|---:|---:|---:|
| backup_continuity | 5 | 1 | 0 | 3 | 0 |
| compliance_claims | 8 | 1 | 0 | 0 | 0 |
| encryption | 7 | 1 | 2 | 3 | 0 |
| identity_access | 6 | 1 | 0 | 4 | 0 |
| incident_response | 5 | 2 | 1 | 2 | 0 |
| other | 8 | 2 | 2 | 2 | 0 |
| people_training | 4 | 0 | 2 | 2 | 0 |
| product_ai | 1 | 0 | 0 | 0 | 0 |
| vendors_subprocessors | 2 | 1 | 0 | 0 | 1 |
| vulnerability_mgmt | 4 | 0 | 0 | 3 | 0 |

Notes:
- This baseline was recorded before retrieval improvements.
- The held-out split must not be used for tuning.
- One unsafe answer occurred, so the abstain gate is required before final evaluation.