# Raw evidence

Use a new exclusive directory for every collection. Preserve plans, source/config/corpus hashes, environment records, JSONL episodes, model request/response diagnostics where applicable, and failed attempt records. Do not overwrite results or manually edit them to improve an outcome.

Demonstrations and smoke subsets are engineering evidence. The retained Qwen seven-case gate in `evidence/qwen-operational-v6/` is historical engineering feasibility evidence bound to its original source commit. Neither is a final primary result.

`primary-final-v1/` preserves the capped v1 run and its failed latency target. `primary-final-v2/` preserves a later uncapped intermediate run, but its snapshot used a v1 filename and it was not frozen against the new `primary-matrix-v2.yaml`. Both raw histories are immutable and must not be relabeled. The optional 36-job Qwen pilot has not been collected. Keep its denominator separate if run later. Derived scores/tables belong under `analysis/`, not inside immutable raw directories.
