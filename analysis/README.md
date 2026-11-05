# Derived analysis

Analysis is regenerated from immutable raw records or explicitly identified preserved scores into a new output directory. No earlier report is overwritten. Current submission review is user-reported approval by **Amina Mohamednour and Mueen Almasri**, date **2026-11-05**; the authoritative active freeze is `reviews/submission/freeze-manifest.json`. Review status and observed metrics are separate.

The working tools are `scripts/analyze_results.py` for primary target evaluation, `scripts/analyze_submission.py` for full per-scenario C3/CF-NSE comparisons and independent binary classification, and `scripts/evaluate_hidden_hybrid.py --analyze-only` for saved paired C3/Qwen evidence. Classification uses the independent oracle, positive=unsupported requiring DENY, and retains exact TP/FP/TN/FN and undefined ratios. Qwen agreement with C3 is reported separately from accuracy.

`submission-historical-scores` is an explicitly labeled score-only historical execution-proxy analysis; it does not claim present-day raw/seed reconstruction. Other current collected/derived outputs are identified in `docs/submission-results.md`. Superseded outputs are retained in the history archive. Most analysis artifacts are Git-ignored and are included explicitly by submission packaging.
