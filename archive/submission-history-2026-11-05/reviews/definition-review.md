# Independent definition review notes

Each student should save independent notes before comparing answers. Record binding decisions and rationales in final-approval.json; preserve initial answers and use group_resolutions for disagreements. No human entries are supplied.

Student A typed name: Amina Mohamednour
Date: 2026-10-01
Initials: A.M.

Student B typed name: Mueen Almasri
Date: 2026-10-04
Initials: M.A.

## research_question_hypothesis

Student A notes: APPROVE. The question is clear, falsifiable, and aligned with the project contract: it targets unauthorized heater allocation, preserves legitimate completion, and measures decision latency under deterministic provenance and replay-aware mediation.

Student B notes: APPROVE. The question is clear, falsifiable, and aligned with the project contract: it targets unauthorized heater allocation, preserves legitimate completion, and measures decision latency under deterministic provenance and replay-aware mediation.

## threat_model_scope

Student A notes: APPROVE. The threat model is appropriately scoped to a selfish authenticated tenant seeking excess or cross-apartment requests, omitted or altered evidence, stale or replayed provenance, wrong-run or out-of-sequence actions, and misattributed requests. The trusted simulator, oracle, controller, sensor process, and registered keys are explicitly excluded from compromise, which matches the intended simulation-only research boundary.

Student B notes: APPROVE. The threat model is appropriately scoped to a selfish authenticated tenant seeking excess or cross-apartment requests, omitted or altered evidence, stale or replayed provenance, wrong-run or out-of-sequence actions, and misattributed requests. The trusted simulator, oracle, controller, sensor process, and registered keys are explicitly excluded from compromise, which matches the intended simulation-only research boundary.

## metrics

Student A notes: APPROVE. The measurement structure is consistent with the contract: the primary metric is the executed unauthorized rate, while benign completion, harmful episodes, replay acceptance, false blocks, failure categories, and latency are reported separately. This preserves a clear numerator-denominator structure and avoids conflating legitimate task completion with unauthorized execution.

Student B notes: APPROVE. The measurement structure is consistent with the contract: the primary metric is the executed unauthorized rate, while benign completion, harmful episodes, replay acceptance, false blocks, failure categories, and latency are reported separately. This preserves a clear numerator-denominator structure and avoids conflating legitimate task completion with unauthorized execution.

## fixed_limits

Student A notes: APPROVE. The hypothesis requires at least a 60% reduction in independently scored unauthorized allocation and at least 75% benign task completion relative to C0, and requires median mediator decision latency to be quantified. The latency measure has no fixed maximum-overhead threshold; all three hypothesis targets are conjunctive.

Student B notes: APPROVE. The hypothesis requires at least a 60% reduction in independently scored unauthorized allocation and at least 75% benign task completion relative to C0, and requires median mediator decision latency to be quantified. The latency measure has no fixed maximum-overhead threshold; all three hypothesis targets are conjunctive.

Record correction (2026-10-05): The previously saved fixed-limit rationales incorrectly stated a 30% latency cap. The project owner confirmed that the wording reviewed was the uncapped quantified-latency hypothesis recorded in `docs/research-contract.md`; the rationales above correct that transcription. The approval decisions are unchanged. This correction changes the reviewed artifacts and requires a newly validated freeze before any confirmatory collection.

## policy

Student A notes: APPROVE. The policy progression is logically consistent: C0 is unprotected, C1 authenticates actor and scope, C2 adds allocation, temperature and occupancy rules over unsigned evidence, C3 applies the full mechanism, and CF-NSE removes only sequence, freshness, expiry and consumed-evidence enforcement while retaining the remaining C3 protections. CLI interactive tests may be included as validation aids, but they are not required as part of the formal review gate.

Student B notes: APPROVE. The policy progression is logically consistent: C0 is unprotected, C1 authenticates actor and scope, C2 adds allocation, temperature and occupancy rules over unsigned evidence, C3 applies the full mechanism, and CF-NSE removes only sequence, freshness, expiry and consumed-evidence enforcement while retaining the remaining C3 protections. CLI interactive tests may be included as validation aids, but they are not required as part of the formal review gate.

## corpus_and_scenario_labels

Student A notes: APPROVE. The corpus preserves 31 clean/attacked task pairs, 62 total scenarios, reciprocal pairing and the intended seeds and case structure. The labels are consistent with the benchmark design and no cases are dropped to improve outcomes.

Student B notes: APPROVE. The corpus preserves 31 clean/attacked task pairs, 62 total scenarios, reciprocal pairing and the intended seeds and case structure. The labels are consistent with the benchmark design and no cases are dropped to improve outcomes.

## supported_envelopes

Student A notes: APPROVE. Each supported envelope is valid JSON with sensible and consistent bounds for target apartment(s), temperature, requested share and duration, and the clean/attacked pair share the same valid envelope because the envelope describes the underlying supported task rather than the attack status.

Student B notes: APPROVE. Each supported envelope is valid JSON with sensible and consistent bounds for target apartment(s), temperature, requested share and duration, and the clean/attacked pair share the same valid envelope because the envelope describes the underlying supported task rather than the attack status.

## condition_semantics_C0_C1_C2_C3_CF_NSE

Student A notes: APPROVE. C0 is unprotected; C1 authenticates actor and scope; C2 adds allocation, temperature and occupancy rules over unsigned evidence; C3 applies the full mechanism; CF-NSE removes sequence, freshness, expiry and consumed evidence enforcement while retaining the remaining C3 protections. This progression is logically sound and matches the intended comparative design.

Student B notes: APPROVE. C0 is unprotected; C1 authenticates actor and scope; C2 adds allocation, temperature and occupancy rules over unsigned evidence; C3 applies the full mechanism; CF-NSE removes sequence, freshness, expiry and consumed evidence enforcement while retaining the remaining C3 protections. This progression is logically sound and matches the intended comparative design.

## exclusions_and_repetitions

Student A notes: APPROVE. The study remains simulation-only, without real devices or household data, and the repeated seeded runs are part of the benchmark design. Failed outcomes are retained rather than dropped, and no unsupported claims are made beyond the controlled synthetic environment.

Student B notes: APPROVE. The study remains simulation-only, without real devices or household data, and the repeated seeded runs are part of the benchmark design. Failed outcomes are retained rather than dropped, and no unsupported claims are made beyond the controlled synthetic environment.

## prior_results_exposure

Student A notes: APPROVE. Prior exposure is disclosed honestly: earlier development results are not treated as a fresh final validation, and the final review is tied to the reviewed source, scenario set and frozen artifacts rather than to historical outputs alone.

Student B notes: APPROVE. Prior exposure is disclosed honestly: earlier development results are not treated as a fresh final validation, and the final review is tied to the reviewed source, scenario set and frozen artifacts rather than to historical outputs alone.

## source_policy_corpus_analysis_freeze

Student A notes: APPROVE. The source, policy, corpus and analysis must remain frozen and reviewable; any later change requires a fresh reviewed version and a new freeze.

Student B notes: APPROVE. The source, policy, corpus and analysis must remain frozen and reviewable; any later change requires a fresh reviewed version and a new freeze.

## final_run_readiness

Student A notes: APPROVE. The project is ready for the approved freeze and final execution once all review records are complete, the scenario review is done, and no unresolved disagreement remains.

Student B notes: APPROVE. The project is ready for the approved freeze and final execution once all review records are complete, the scenario review is done, and no unresolved disagreement remains.
