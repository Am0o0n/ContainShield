# ContainShield Submission Results

## 1. Purpose

This document consolidates all reported ContainShield results available for the submitted project.

It covers:

- primary evaluation completion;
- security-condition results;
- hypothesis assessment;
- unauthorized execution;
- harmful episodes;
- benign completion;
- false blocks;
- replay and time-related evidence attacks;
- gateway latency;
- the CF-NSE ablation;
- the optional Qwen adviser evaluation;
- hybrid C3/Qwen execution;
- student review;
- evidence locations;
- limitations.

The numerical tables are aggregate results derived from preserved episode-level evidence. The raw JSON, JSONL, CSV, trace, manifest, and snapshot files remain under the project’s result and evidence directories.

---

# 2. Research question

**Can ContainShield reduce unauthorized use of a shared heater while preserving legitimate task completion?**

---

# 3. Primary hypothesis

The active primary hypothesis has two conjunctive acceptance criteria:

| Criterion | Required result |
| --- | ---: |
| Reduction in unauthorized execution under C3 relative to C0 | At least 60% |
| Benign task completion under C3 | At least 75% |

Both criteria must pass for the primary hypothesis to pass.

Gateway latency is reported using median, p95, absolute overhead, and relative overhead. Latency is descriptive and is not a pass/fail threshold.

Additional evaluated measures include:

- harmful attacked episodes;
- false blocks;
- consumed-evidence replay acceptance;
- broad replay/time acceptance;
- infrastructure completion;
- gateway decision latency;
- optional Qwen adviser accuracy;
- hybrid execution accuracy.

---

# 4. Evaluation design

## 4.1 Primary matrix

| Evaluation component | Value |
| --- | ---: |
| Canonical scenarios | 62 |
| Matched clean/attacked pairs | 31 |
| Clean scenarios | 31 |
| Attacked scenarios | 31 |
| Primary security conditions | 5 |
| Seeds per scenario and condition | 3 |
| Episodes per condition | 186 |
| Clean episodes per condition | 93 |
| Attacked episodes per condition | 93 |
| Total planned jobs | 930 |

The job-count calculation is:

```text
62 scenarios × 5 conditions × 3 seeds = 930 jobs
