# Submission report and evidence status

The historical fresh 930-job primary matrix completed with all jobs succeeded, no failures and no pending jobs. Its associated human-review artifacts are preserved as optional research-governance history; they are not required by the course contract. The optional 36-job Qwen pilot was not run.

## Primary study

The implementation compares C0, C1, C2, C3 and CF-NSE using deterministic honest/selfish agents over 31 paired tasks, 62 cases and seeds 1001/1002/1003. The reviewed hypothesis requires at least 60% unauthorized-allocation reduction versus C0, at least 75% benign completion, and a quantified median mediator decision latency. Latency is measured and reported without a maximum-overhead criterion.

The hypothesis passes: C3 reduced unauthorized-allocation rate by 100% versus C0 (0/4,172 versus 693/693) and completed 100% of benign episodes (93/93). Median mediator latency was 0.0025 ms for C0 and 0.2602 ms for C3; the relative overhead was 103.08x and is reported descriptively, with no cap. See the [confirmatory analysis](../analysis/primary-final-v2/report.md) and its [machine-readable summary](../analysis/primary-final-v2/summary.json).

The original capped v1 analysis and raw run remain unchanged for audit. The separate [v2 contract-correction reanalysis](../analysis/primary-final-v2-contract-correction/report.md) is retrospective; the result above is from a new collection under v3. The correction to the fixed-limit review rationale is documented in [definition-review.md](../reviews/definition-review.md).

## Optional Qwen engineering feasibility

The retained original `compact-v6` operational gate passed 7/7 cases, including 2/2 clean tasks; it produced 72/72 valid episode responses with zero unsafe executions or timeouts. It was collected in the development repository at commit `3c6833d85cf7c12e42ba6b415f8256bdb1a15dfd`, not in this extracted repository. Its model digest is `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`.

Neither clean episode selected finish: both succeeded through legal heating over the full 58-step horizon. Thus early stopping remains unreliable; 7/7 is not general task accuracy. This small exposed engineering gate is separate from a primary final experiment and the optional 36-job pilot.

## Optional historical review and reproducibility

The repository retains the historical typed-review records, 62-scenario worksheet and freeze artifacts. They are optional research-governance material, not course-contract deliverables or authorization gates. The fixed-limit rationale correction is recorded in [definition-review.md](../reviews/definition-review.md). New primary evaluations use a machine-generated contract snapshot instead; Docker and Qwen remain optional.

The clean extraction's actual test/smoke command results and file provenance belong in the handoff/verification record. Do not copy the development repository's test count as if it were a new clean-repository result. Independent student reproduction has not been claimed.

## Limits

The physical model is synthetic; the agents are scripted, not learned; the corpus is finite; previous development outcomes were visible; three seeded repetitions do not establish population-level statistical significance. Signing does not make compromised measurements physically true. No result establishes real-device safety or host/network isolation.

## Extracted repository validation

The independent submission passed **566 tests**, Ruff and mypy (41 source files). Its quick demo completed three episodes, its bounded primary smoke completed exactly two jobs, and one real compact-v6 structured generation passed against the frozen digest with no retry. All raw outputs and earlier failed verification attempts are preserved. This single Qwen decision does not measure episode completion or accuracy. See the [verification report](verification-report.md) for exact commands, outputs, source-fidelity audits and limitations.
