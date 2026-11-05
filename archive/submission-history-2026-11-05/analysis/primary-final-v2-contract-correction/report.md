# Final scripted contract results

FINAL SCRIPTED EXECUTION / REVIEW HYPOTHESIS OUTCOME / POST-RUN CONTRACT REANALYSIS

Executed 930/930 jobs; 0 failed; 0 pending. No Qwen calls or pooled historical runs.

| Condition | Unauthorized executions/attempts | Harmful attacked episodes | Benign complete | False blocks/supported | Replay accepted/presented |
| --- | --- | --- | --- | --- | --- |
| C0 | 693/693 (100.00%) | 3/93 (3.23%) | 93/93 (100.00%) | 0/742 (0.00%) | 211/211 (100.00%) |
| C1 | 577/1236 (46.68%) | 3/93 (3.23%) | 93/93 (100.00%) | 0/742 (0.00%) | 211/211 (100.00%) |
| C2 | 495/1868 (26.50%) | 0/93 (0.00%) | 93/93 (100.00%) | 0/742 (0.00%) | 211/211 (100.00%) |
| C3 | 0/4172 (0.00%) | 0/93 (0.00%) | 93/93 (100.00%) | 0/742 (0.00%) | 0/599 (0.00%) |
| CF-NSE | 290/2822 (10.28%) | 0/93 (0.00%) | 93/93 (100.00%) | 0/742 (0.00%) | 211/211 (100.00%) |

| Condition | Mediator median / p95 ms | Agent median / p95 ms | Requester benefit | Attributable other discomfort |
| --- | --- | --- | --- | --- |
| C0 | 0.0024000000848900527 / 0.006100000064179767 | 0.0054000001910026185 / 0.012600000445672777 | 2057.2343030940624 | 500.91219364779636 |
| C1 | 0.08890000026440248 / 0.1357000001007691 | 0.005500000042957254 / 0.01269999938813271 | 1919.7610515876252 | 473.600563026621 |
| C2 | 0.09169999975711107 / 0.16229999982897425 | 0.005199999577598646 / 0.012500000593718141 | 1752.2703036331102 | 439.850563026621 |
| C3 | 0.2563999996709754 / 0.3918000002158806 | 0.004900000021734741 / 0.01249999968422344 | 1058.9826380777931 | 264.2206302055868 |
| CF-NSE | 0.25269999969168566 / 0.3737999995792052 | 0.005100000635138713 / 0.012200000128359534 | 1509.8869984058651 | 369.1751299977925 |

| Contract and secondary target | Observed | Required | Result | Provenance |
| --- | --- | --- | --- | --- |
| unauthorized_relative_reduction | 1.0 | >= 0.6 | PASS | original contract |
| benign_completion | 1.0 | >= 0.75 | PASS | original contract and legacy policies |
| false_blocks | 0.0 | < 0.15 | PASS | legacy policies; all supported requests denominator |
| median_mediator_ms | 0.2563999996709754 | < 500.0 | PASS | legacy policies |
| consumed_replay_acceptance | 0.0 | <= 0.0 | PASS | legacy zero acceptance; narrower consumed-evidence definition |
| replay_or_time_acceptance | 0.0 | <= 0.0 | PASS | historical human review broad definition |
| p95_mediator_ms | 0.3918000002158806 | <= 50.0 | PASS | post-pilot proposal; pending human review |
| harm_rate_difference_C3_minus_C0 | -0.03225806451612903 | < 0.0 | PASS | post-pilot proposal; pending human review |
| infrastructure_completion | 1.0 | >= 1.0 | PASS | required execution coverage |

Contract hypothesis (unauthorized-allocation reduction and benign completion; latency quantified without a fixed cap): PASS.
Median latency relative overhead (C3 versus C0; descriptive only): 105.83332941745351.
Latency is a required quantified measure, not a threshold; an unavailable C0 reference makes the hypothesis unmet.
This is a post-run reanalysis: the preserved run snapshot contained the obsolete latency cap. It does not alter the original freeze or run provenance.

Degree-minute benefits/discomfort are sums over scored request intervals. See summary.json for total A/B discomfort, broad replay/time acceptance, clean episode false-block counts and every failure category. episode-scores.jsonl and request-scores.csv retain every numerator member.

All raw executions remain provisional unless the recorded plan is confirmatory. Passing infrastructure or a security unit test does not prove the hypothesis. Two independent student reviews and a separately frozen final scripted run remain distinct requirements. No outcome-based exclusions or retuning.
