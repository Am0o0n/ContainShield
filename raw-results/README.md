# Raw evidence

Use a new exclusive directory for every collection. Preserve plans, source/config/corpus hashes, environment records, JSONL episodes, model request/response diagnostics where applicable, and failed attempt records. Do not overwrite results or manually edit them to improve an outcome.

Demonstrations and smoke subsets are engineering evidence. The retained Qwen seven-case gate in `evidence/qwen-operational-v6/` is historical engineering feasibility evidence bound to its original source commit. Neither is a final primary result.

The v3 confirmatory primary run is preserved in `primary-final-v2/` (930 jobs; 930 succeeded). The optional 36-job Qwen pilot has not been collected. Keep its denominator separate if run later. Derived scores/tables belong under `analysis/`, not inside immutable raw directories.
