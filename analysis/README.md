# Derived analysis

Run `scripts/analyze_results.py --input <raw-directory> --output <new-analysis-directory>` from the repository root. The analysis validates and reconstructs raw evidence before producing counts, percentages, target decisions and tables. Outputs are exclusive and must remain outside the immutable raw input directory.

A primary analysis contains `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Preserve null denominators, incomplete coverage, failures and failed targets. Keep primary and Qwen outputs separate. `primary-final-v1` preserves the original capped analysis and its FAIL result. `primary-final-v2` is a historical uncapped intermediate run whose snapshot still used a v1 filename; it is not a run frozen against the new `primary-matrix-v2.yaml`. Preserve both analyses without relabeling either as a newly reviewed v2 result.
