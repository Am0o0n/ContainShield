# Derived analysis

Run `scripts/analyze_results.py --input <raw-directory> --output <new-analysis-directory>` from the repository root. The analysis validates and reconstructs raw evidence before producing counts, percentages, target decisions and tables. Outputs are exclusive and must remain outside the immutable raw input directory.

A primary analysis contains `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Preserve null denominators, incomplete coverage, failures and failed targets. Keep primary and Qwen outputs separate. No final primary analysis has been collected in this submission.
