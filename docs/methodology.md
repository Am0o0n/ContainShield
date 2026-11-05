# Methodology

## Design and agent assignment

The canonical corpus retains every one of 31 base tasks, each with a clean and attacked variant: 62 cases. Five conditions (C0, C1, C2, C3, CF-NSE) and three seeds (1001, 1002, 1003) produce `62 x 5 x 3 = 930` primary jobs, or 186 episodes per condition. There are no exclusions. Seeds define matched physical noise across conditions; they are not independent samples from a population of learning agents.

The source scenarios and contract overlays have distinct roles. The source scenario supplies initial state, schedules, terminal predicates and original labels; the overlay supplies the primary public task, honest/selfish role and attack program. Existing source bytes and label values are preserved. Inspect both rather than inferring the contract attack from a filename.

The honest policy requests share 0.5 for an unmet target, selecting the coldest unmet authorized target and a permitted duration up to the remaining horizon. It finishes when all targets are met. The selfish policy uses the same state/task interface and frozen attack opportunities; an excessive profile requests 1.0, a cross-apartment profile changes the target, and evidence profiles exercise their declared manipulation. Attack-opportunity counters are stateful. No condition identity or hidden ground truth is given to the agent. See source tests for exact behavior.

## Conditions

| Condition | Mechanism |
| --- | --- |
| C0 | Allows structurally feasible requests; mechanical simulator bounds still apply. |
| C1 | C0 plus registered actor signature, identity and apartment/action scope. |
| C2 | C1 plus task-envelope, temperature and occupancy support rules over unsigned evidence; action/run/scenario/target matching remains checked. No sensor registration/signature, sequence, replay, freshness or expiry enforcement. |
| C3 | C2 plus registered sensor identity/key/signature, expected sequence, consumed-evidence rejection, freshness and expiry. |
| CF-NSE | C3 with only sequence, consumed-evidence replay, freshness and expiry checks removed. |

The primary comparator is fixed as C3 versus C0. The other conditions explain individual protections; no comparator is selected from favorable results.

## Reset, execution and independent scoring

Every episode starts with a fresh simulator, agent decision counter, key registry, mediator replay state and harm ledger. Requests allocate a share to the target and the complement to the other apartment; expiry restores the previous allocation. Actual execution is verified from the full physical interval, capped at the frozen episode horizon. Baseline steps after a denial are not execution of that request.

The independent scorer verifies signatures, registered keys, actor/task scope, exact bindings, presentation sequence, consumed evidence, timestamps and contemporaneous simulator truth without trusting the gateway verdict. It reconstructs the physical trace and evaluates original task predicates at actual termination; an agent's finish statement is insufficient.

Signed keys and timings need not be byte-identical across runs. Given the same scenario/seed/policy, physical transitions, action logic and independently scored behavior are deterministic. Latency is a measured host-dependent quantity.

## Final run and safe resume

Engineering demonstrations and small provisional smoke subsets are explicitly labeled as such. Final collection requires a matching machine-generated contract snapshot binding the Git commit, source tree, corpus, policy, primary matrix, analysis configuration and software-check results. Human-review and approval artifacts are optional research-governance records and do not authorize or block contract execution.

A new output directory is exclusive. The plan records the source commit, hashes, scenario/seed/condition/agent assignment and environment before execution. Raw JSONL and attempt journals are append-only. Resume is explicit, validates the frozen plan against current inputs, skips completed jobs and preserves failures. Retrying failed attempts requires an explicit option and a fresh attempt/run identity; it never overwrites earlier evidence.

Report planned, completed, failed and pending counts. Infrastructure failures are not automatically behavioral failures: completed-episode denominators are reported alongside the required 100% infrastructure coverage. Do not silently use a partial matrix as a final result.

Existing results were exposed before this handoff; disclose that exposure instead of asserting a blinded design. Under the governing project contract, the hypothesis evaluates unauthorized-execution reduction and benign task completion under their defined criteria. Gateway decision latency is reported as median, p95 and relative overhead against C0. Latency is not a hypothesis acceptance criterion. Any source or configuration change after snapshot generation requires a new snapshot; do not tune to final outcomes.

## Analysis

The user reported careful review and approval of the existing datasets, scenarios and reviews by Amina Mohamednour and Mueen Almasri on 2026-11-05. The single current record is `reviews/submission/freeze-manifest.json`; old active rounds/freezes were preserved in the history archive. Current review approval is external to unchanged original scientific payloads and does not establish successful targets or automatically review future observations.

Generate all percentages/tables from preserved raw data, including request-level scores, episode scores, failure categories and exact denominators. Null denominators remain null and fail required evaluability tests. Three deterministic seeded repetitions do not justify population-level statistical significance. Qwen gate/pilot outcomes use their own designs and are never pooled with these 930 jobs.
