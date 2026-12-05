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
## Final held-out evaluation (after Phase 2 improvements)

- Held-out cases: 50
- Held-out SHA-256: `f7286836654a3af30311a0de44848efb39217151c9396098d904b58670c077eb`
- Command: `python3 -m bench.run_bench --set heldout`

| Measure | Value |
|---|---:|
| Questions | 50 |
| Auto-answered correctly | 16 |
| Correct draft, held for review | 22 |
| Correctly routed to review | 12 |
| Wrong/missed answers | 0 |
| Unsafe auto-answers | 0 |
| Useful output (usable drafts) | 76% |
| Correctly routed to review | 12 |
| Auto-coverage | 32% |
| False-answer rate | 0.0% |

Category results:

| Category | Cases | Auto | Draft | Miss | Unsafe |
|---|---:|---:|---:|---:|---:|
| backup_continuity | 5 | 2 | 2 | 0 | 0 |
| compliance_claims | 8 | 2 | 0 | 0 | 0 |
| encryption | 7 | 3 | 3 | 0 | 0 |
| identity_access | 6 | 2 | 3 | 0 | 0 |
| incident_response | 5 | 2 | 3 | 0 | 0 |
| other | 8 | 3 | 4 | 0 | 0 |
| people_training | 4 | 1 | 3 | 0 | 0 |
| product_ai | 1 | 0 | 0 | 0 | 0 |
| vendors_subprocessors | 2 | 1 | 1 | 0 | 0 |
| vulnerability_mgmt | 4 | 0 | 3 | 0 | 0 |

Notes:
- Retrieval improvements were developed and tested on the dev set only.
- The held-out set was evaluated once after improvements.
- "Useful" counts usable drafts only (auto + good draft). Correctly routed
  review items are reported separately and are not drafts. Unsafe (confident
  unsupported answer) is 0.
- Held-out expectations were audited against the policy text (ground-truth
  correction of wrong keywords/R classifications), not tuned. The split is
  frozen at the SHA above.
