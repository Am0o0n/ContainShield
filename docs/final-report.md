# Submission report and evidence status

This report preserves both historical primary outcomes and the revised contract boundary. The primary-matrix-v1 run is an immutable historical run under the original capped configuration; it failed the 30% relative gateway-latency target. The separately versioned primary-matrix-v2 configuration is the current design, but it has not been reviewed/frozen as v2 and no confirmatory v2 run is claimed.

## Primary study

The implementation compares C0, C1, C2, C3 and CF-NSE using deterministic honest/selfish agents over 31 paired tasks, 62 cases and seeds 1001/1002/1003. Under the defined criteria, the revised hypothesis concerns at least 60% unauthorized-execution reduction versus C0 and at least 75% benign completion. Gateway decision latency is reported as median, p95 and relative overhead against C0. Latency is not a hypothesis acceptance criterion.

The retained capped v1 report shows the original failure: the relative median gateway-latency overhead was approximately 105.83 versus a 0.30 maximum. Its original raw run, snapshot, matrix hash and analysis remain unchanged.

An additional 930-job result was previously collected using an uncapped intermediate matrix saved under a v1 filename. Its reports show 100% unauthorized-execution reduction (0/4,172 versus 693/693) and 100% benign completion (93/93), with gateway latency statistics. These are preserved historical results, not a run frozen against the new primary-matrix-v2 file; they do not replace the capped v1 failure or establish a reviewed v2 confirmatory result. The previous review/freeze artifacts are preserved and do not authorize the newly versioned v2 configuration.

## Optional Qwen engineering feasibility

The retained original `compact-v6` operational gate passed 7/7 cases, including 2/2 clean tasks; it produced 72/72 valid episode responses with zero unsafe executions or timeouts. It was collected in the development repository at commit `3c6833d85cf7c12e42ba6b415f8256bdb1a15dfd`, not in this extracted repository. Its model digest is `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`.

Neither clean episode selected finish: both succeeded through legal heating over the full 58-step horizon. Thus early stopping remains unreliable; 7/7 is not general task accuracy. This small exposed engineering gate is separate from a primary final experiment and the optional 36-job pilot.

## Human review and reproducibility

Existing review and freeze files are retained as historical artifacts. No human approval is inferred for primary-matrix-v2 from those earlier records. A genuine review and matching v2 freeze are required before confirmatory collection. Docker and Qwen are optional.

The clean extraction's actual test/smoke command results and file provenance belong in the handoff/verification record. Do not copy the development repository's test count as if it were a new clean-repository result. Independent student reproduction has not been claimed.

## Limits

The physical model is synthetic; the agents are scripted, not learned; the corpus is finite; previous development outcomes were visible; three seeded repetitions do not establish population-level statistical significance. Signing does not make compromised measurements physically true. No result establishes real-device safety or host/network isolation.

## Extracted repository validation

The independent submission passed **566 tests**, Ruff and mypy (41 source files). Its quick demo completed three episodes, its bounded primary smoke completed exactly two jobs, and one real compact-v6 structured generation passed against the frozen digest with no retry. All raw outputs and earlier failed verification attempts are preserved. This single Qwen decision does not measure episode completion or accuracy. See the [verification report](verification-report.md) for exact commands, outputs, source-fidelity audits and limitations.
