# Derived analysis

Run `scripts/analyze_results.py --input <raw-directory> --output <new-analysis-directory>` from the repository root. The analysis validates and reconstructs raw evidence before producing counts, percentages, target decisions and tables. Outputs are exclusive and must remain outside the immutable raw input directory.

A primary analysis contains `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Preserve null denominators, incomplete coverage, failures and failed targets. Keep primary and Qwen outputs separate. `primary-final-v1` preserves the original capped analysis; [primary-final-v2-contract-correction](primary-final-v2-contract-correction/) is a retrospective reanalysis of that data; [primary-final-v2](primary-final-v2/) is the historical 930-job primary analysis. Its accompanying freeze is preserved as optional research-governance history, not as a course-contract requirement.
