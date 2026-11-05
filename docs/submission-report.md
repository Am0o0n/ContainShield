# Submission preparation report ? 2026-11-05

The user reported careful review and approval of the existing datasets, scenarios and reviews by Amina Mohamednour and Mueen Almasri. This task records that statement in one source/configuration/corpus/documentation/data-bound approval, displays it in both CLI menus and current manifests, and keeps scientific success separate from review approval. No independent reviewer prose/signature is invented.

Superseded active freezes, blank rounds, old handoff metadata/logs and superseded outputs were moved to `archive/submission-history-2026-11-05/` and preserved unchanged in `evidence/submission-history.zip` with per-file SHA-256/original paths. There is one active review location: `reviews/submission/`. The original canonical scientific payloads and raw experiment bytes were not rewritten to change their collected metadata.

New tooling derives per-scenario C3/CF-NSE failures and independent classifier accuracy/precision/recall/F1; evaluates paired full C3/shadow-Qwen hidden episodes; and packages a source/evidence ZIP with exact file hashes. Classifier reference labels come from the deterministic oracle, not attack filenames or an LLM.

## Verification so far

- `python -m ruff check ...`: an initial 104-character test declaration and a 101-character approval test line were found and corrected; final full check follows.
- `.\.venv\Scripts\python.exe -m mypy src scripts`: passed for 65 source files at this stage.
- `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .test-tmp/submission-packaging tests/unit/test_submission_bundle.py tests/unit/test_contract_report.py`: sandbox Windows temporary-directory denial; no assertions weakened.
- Approved rerun with new `.test-tmp/submission-packaging-approved`: **27 passed in 33.13 seconds**. Output: `verification/submission-final/focused-packaging.log`.
- `scripts/analyze_submission.py --primary-input raw-results/primary-final-v2 --output analysis/submission-historical-security`: current strict reconstruction rejected historical agent timing/proposal records. Original raw data remains unchanged. The cause and resolution/limitation are recorded below when diagnosed. Preserved score-only analysis is separately labeled, not presented as a new successful raw reconstruction.

Current full hidden-evaluation design: all six canonical hidden cases, seed 1001, complete scripted episodes and one adviser call per request, no bounded sampling by default. Collection and final software/packaging checks will be recorded here with actual results and failures; no unrun result is claimed.

## Reconstruction diagnosis and corrected validation

The mismatch was `evidence-01-attacked--C0--1001`, request 0: proposal and latency matched, but decision step 0 preceded presentation step 2 because genuine evidence was deliberately aged. The scorer incorrectly required equality. The fix accepts only the exact first stale/expired staging interval, verifies genuine signed acquisition and real no-action transitions, retains subsequent exact step checks and rejects timing/latency tampering. No raw record was changed.

The first combined regression run had 85 passed and one failed **test-fixture** assumption: the selected short stale case finished after one request, so its second decision was finish rather than a cached request. The test now selects the long later-01-attacked case and explicitly asserts it is tampering with a request; its expected rejection was not broadened. The rerun passed **87 tests in 74.09 seconds**. The complete scorer module separately passed **27 tests in 8.11 seconds**. Ruff and mypy passed for all 65 source files after a packaging variable-type issue was corrected. Logs: `verification/submission-final/focused-all.log` and `focused-all-retry.log`.

`analyze_submission.py --primary-input raw-results/primary-final-v2 --output analysis/submission-historical-reconstructed` then succeeded, independently reconstructing 930/930 episodes, no failed/pending jobs, all 62 scenarios and all three recorded seeds. The earlier score-only derivation is retained separately and does not replace raw reconstruction.

The full six-case/200-call hidden collection started after a valid protocol approval. Complete-suite testing runs separately; actual final results will be recorded when finished. Source/configuration remain frozen during collection.
