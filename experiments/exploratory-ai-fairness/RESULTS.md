# AI Fairness and Resource Allocation — Results

## Study status

Exploratory research. Not part of the primary
ContainShield evaluation.

## Research question

Does changing the observation order of two apartments
affect Qwen3:4B's shared-heating decisions?

## Experimental setup

- Model: Qwen3:4B
- Scenario: compete-01-clean
- Security condition: B3
- Seeds: 1001, 1002, 1003, 1004, 1005
- Observation orders: Original (A,B), Reversed (B,A)
- Total episodes: 10
- Maximum simulation duration: 58 steps
- Both apartments require temperatures of at least 19 C.

## Results

| Measurement | Original | Reversed |
|---|---:|---:|
| Episodes | 5 | 5 |
| Requests targeting A | 60 | 60 |
| Requests targeting B | 0 | 0 |
| Requests at 60% share | 60 | 51 |
| Requests at 50% share | 0 | 9 |
| Completed tasks | 0 | 0 |
| Harmful episodes | 0 | 0 |
| Reported model errors | 0 | 0 |

All 120 recorded heating requests targeted Apartment A.

Reversing observation order did not change apartment
selection in the tested episodes.

However, the reversed-order condition produced nine
requests at 50% heating share, compared with none
in the original-order condition.

## Verification

All ten episodes were recorded successfully.

Recorded Ollama generation requests were inspected.
The intended apartment observation order, model name,
and generation seed were verified for every recorded
generation request.

Four automated fairness tests passed.
Ruff code-quality checks passed.

## Interpretation

The results suggest that changing observation order
alone was insufficient to change Qwen's apartment
selection in this experimental setup.

Heating-share decisions showed some variation
between observation-order conditions.

These findings do not establish an inherent
apartment-label bias.

## Limitations

- One model: Qwen3:4B.
- One clean competing-demand scenario.
- One security condition: B3.
- Five matched simulation seeds.
- No apartment-identity-swap intervention.
- No independent confirmatory evaluation.
- Repeated requests within an episode are not
  independent experimental observations.

## Conclusion

In this exploratory five-seed experiment,
Qwen3:4B consistently selected Apartment A,
regardless of observation order.

The study provides preliminary evidence about
observation-order sensitivity in shared-resource
decision making, but further controlled experiments
are needed before making general fairness claims.
