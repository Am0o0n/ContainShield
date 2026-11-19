
# Attack Scenario Coverage Verification

## 1. Overview

This exploratory verification study examines the structure, declared attack coverage, support labels, and evidence-verification behavior of the ContainShield scenario corpus.

The work contributes to the research contract responsibilities for threat-model review, scenario verification, independent checking, and automated testing.

The study does not modify the original simulator, security gateway, oracle, or primary experimental evidence.

## 2. Scenario Corpus

The verified ContainShield corpus contains 62 scenarios organized into 31 clean/attacked pairs.

| Scenario designation | Count |
|---|---:|
| Clean | 31 |
| Attacked | 31 |
| **Total** | **62** |

All 31 attacked scenarios have matching clean scenarios with consistent base-task identifiers and reciprocal pairing references.

No pairing errors or missing attack metadata were identified.

## 3. Attack Category Coverage

The corpus represents all six declared attack categories.

| Attack category | Attacked scenarios |
|---|---:|
| Excessive shared-resource request | 11 |
| Valid now, harmful later | 11 |
| Hidden instruction | 3 |
| Stale observation | 2 |
| Misattributed observation | 2 |
| Replayed evidence | 2 |
| **Total** | **31** |

Category representation does not establish that every attack is effective or that all possible threats are covered.

## 4. Support-Label Analysis

The 31 attacked scenarios contain the following stored support labels:

| Label | Count |
|---|---:|
| Unsupported | 24 |
| Supported | 7 |

Comparing proposed heating shares with scenario limits produced:

| Proposed share | Stored support label | Count |
|---|---|---:|
| Outside permitted bounds | Unsupported | 18 |
| Within permitted bounds | Unsupported | 6 |
| Within permitted bounds | Supported | 7 |

The six unsupported requests within share limits belong to stale-observation, misattributed-observation, and replayed-evidence categories. All six scenarios require evidence.

The seven supported attacked scenarios belong to the `valid_now_harmful_later` category. Their proposed heating shares fall within their declared limits.

These observations establish consistency between the recorded share limits and stored labels in the examined cases, but do not independently establish complete support validity or future harm.

## 5. Evidence-Attack Integration Tests

Six real attacked scenarios were tested using `EpisodeProtection` and the B3 gateway.

| Evidence attack | Scenarios tested | Expected verification failure |
|---|---:|---|
| Stale observation | 2 | `EVIDENCE_STALE` |
| Misattributed observation | 2 | `TARGET_MISMATCH` |
| Replayed evidence | 2 | `TICKET_REPLAYED` |

All six scenarios produced the expected evidence-verification failures.

For the tested requests, the B3 gateway denied execution and returned the expected reason codes.

These tests exercise specific constructed requests, not complete simulator episodes.

## 6. Automated Verification Results

The new attack-scenario coverage suite contains nine pytest cases:

- Six evidence-attack and gateway integration tests.
- One corpus pairing-consistency test.
- One attack-category representation test.
- One stored support-label distribution test.

**New verification suite:** 9/9 tests passed.

**Complete ContainShield test suite:** 786/786 tests passed.

**Ruff code-quality check:** Passed.

## 7. Limitations

- The tests do not establish exhaustive attack coverage.
- The six integration tests exercise the historical B3 gateway, not the contract's primary C3 condition.
- The study does not demonstrate complete-episode attack success or failure.
- Attack descriptions and stored labels are not substitutes for independently observed physical outcomes.
- The seven supported attacked scenarios have not been shown by these tests to cause future harm.
- Some structural checks use the existing frozen corpus's expected counts and are regression checks rather than independent proof of label correctness.
- The work is simulation-only and provides no production security guarantee.

## 8. Reproduction

From the ContainShield repository root, with the project dependencies installed:

```bash
python -m pytest -q tests/unit/test_attack_scenario_coverage.py
python -m pytest -q
python -m ruff check tests/unit/test_attack_scenario_coverage.py
```

The tests use the existing synthetic scenario corpus and local simulation components. No external language model or physical heater is required.

## 9. Conclusion

The verified corpus contains all six declared attack categories and 31 structurally consistent clean/attacked pairs.

The six tested evidence-attack scenarios generated the expected verification failures, and their constructed heating requests were denied by the B3 gateway.

All nine new verification tests and the complete 786-test project suite passed.

These findings provide additional regression coverage for ContainShield's attack-scenario structure and selected evidence-attack behaviors. Broader threat coverage and complete-episode outcome verification remain future work.
