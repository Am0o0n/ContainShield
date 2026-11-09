# ContainShield Submission Results

## Document purpose

This document records the completed ContainShield evaluation, its aggregate results, the locations of the underlying evidence, and the review procedure completed by the students.

The tables below summarize results derived from saved episode-level records. They are not replacements for the raw JSON, JSONL, CSV, manifests, or simulator traces preserved under `raw-results/`.

---

## Research question

Can ContainShield reduce unauthorized use of a shared heater while preserving legitimate task completion?

## Primary acceptance criteria

The primary hypothesis is accepted only when both criteria are satisfied:

1. Full ContainShield (`C3`) reduces unauthorized execution by at least 60% relative to `C0`.
2. Full ContainShield retains at least 75% benign task completion.

Gateway median, p95, and relative overhead are reported descriptively. Latency is not a hypothesis pass/fail threshold.

Additional reported measures include:

- false blocks;
- consumed-evidence replay acceptance;
- broad replay/time acceptance;
- harmful attacked episodes;
- infrastructure completion;
- agent delay;
- gateway delay;
- physical degree-minute effects.

---

# Primary evaluation

## Evaluation plan

The completed primary evaluation used:

| Component | Value |
| --- | ---: |
| Canonical scenarios | 62 |
| Clean scenarios | 31 |
| Attacked scenarios | 31 |
| Security conditions | 5 |
| Seeds | 3 |
| Planned jobs | 930 |
| Successful jobs | 930 |
| Failed jobs | 0 |
| Pending jobs | 0 |

The five evaluated conditions were:

- `C0`: no gateway security enforcement;
- `C1`: actor authentication and scope enforcement;
- `C2`: C1 plus public task, allocation, occupancy, and evidence-binding rules;
- `C3`: full ContainShield, including signed evidence, sequence, freshness, expiry, and replay-consumption enforcement;
- `CF-NSE`: C3 without sequence, freshness, expiry, and evidence-consumption enforcement.

Each condition contained 186 episodes:

```text
93 clean episodes
93 attacked episodes
