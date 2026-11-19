# Independent Security Label Verification

## 1. Overview

This exploratory verification study examines whether ContainShield correctly classifies heating requests according to scenario-specific supported-action rules and evidence-status requirements.

The work contributes to the research contract responsibilities for supported-envelope checking, independent label verification, and automated testing.

It does not modify the original security gateway, simulator, oracle, or primary experimental evidence.

## 2. Verification Methodology

A separate automated test suite was developed using Python and pytest.

The tests exercise the existing support-classification functions using controlled heating requests, verified scenario definitions, and evidence-status inputs.

The primary test scenario was `compete-01-clean`, supplemented by representative scenarios covering the five distinct supported-action rule combinations.

## 3. Test Coverage

| Category | Test cases |
|---|---:|
| Heating-share, duration and apartment boundaries | 13 |
| Required evidence-status validation | 8 |
| Optional evidence-status behavior | 4 |
| Representative scenario-rule combinations | 5 |
| Unsupported requests across rule groups | 5 |
| Historical support-label fallback | 4 |
| Oracle support-label consistency | 6 |
| **Total** | **45** |

## 4. Scenario Corpus Analysis

The verified ContainShield corpus contains 62 scenarios with explicit supported-action envelopes.

The scenarios contain five distinct combinations of maximum heating share, permitted apartments, and evidence requirements.

| Maximum share | Permitted apartments | Evidence required | Scenarios |
|---|---|---|---:|
| 50% | A and B | No | 8 |
| 50% | A | No | 8 |
| 50% | B | No | 8 |
| 60% | A | No | 26 |
| 60% | A | Yes | 12 |
| **Total** | | | **62** |

All 62 scenarios use supported heating durations of 1–5 steps.

## 5. Verification Results

The independent verification test file completed successfully:

**45 passed in 2.94 seconds.**

The complete ContainShield test suite also completed successfully:

**777 passed in 109.15 seconds.**

Ruff reported no code-quality issues in the new verification file.

No unexpected support classifications were observed in the tested cases.

## 6. Interpretation

The results support the conclusion that ContainShield's support-classification functions behave consistently with the specified rules for the tested inputs.

In particular, the tests confirm the expected behavior at heating-share and duration boundaries, for requester/target matching, and for required versus optional evidence-status flags.

The oracle-consistency tests also confirm that request support and request execution are represented as separate outcomes.

## 7. Limitations

- The 45 cases are automated tests, not 45 complete simulator experiments.
- The tests do not establish exhaustive correctness across all possible requests.
- Only representative scenarios from the five rule combinations were directly exercised.
- Evidence-status tests do not independently validate cryptographic signature verification.
- Oracle-consistency tests do not independently verify physical-effect calculations.
- Historical fallback behavior was tested using controlled scenario copies because all current corpus scenarios have explicit supported-action envelopes.
- Passing tests do not establish production security or real-world heater safety.

## 8. Reproduction

From the ContainShield repository root, with the project's Python dependencies installed:

```bash
python -m pytest -q tests/unit/test_independent_support_verification.py
python -m pytest -q
python -m ruff check tests/unit/test_independent_support_verification.py
```

The verification uses the existing synthetic scenario corpus and requires no real heater or external AI model.

## 9. Conclusion

All 45 newly developed security-label verification cases passed, and the complete 777-test project suite passed.

The results provide additional automated evidence for the correctness of ContainShield's support-classification behavior in the tested scenarios.

Broader scenario coverage, independent oracle calculations, and additional adversarial testing remain opportunities for future verification.
