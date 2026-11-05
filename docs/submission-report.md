# Submission preparation report - 2026-11-05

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

## Commands and preserved evidence

Read-only inspection used `git status --short`, `git diff`, `rg --files`, `rg -n`, `Get-Content`, `Get-ChildItem`, local JSON/JSONL/SHA-256 statistics and the implementation's validators. Archive moves used native PowerShell `Move-Item -LiteralPath` only after resolving every source/destination inside the workspace; a ZIP/original-path/hash manifest preserves 1,530 superseded files. No recursive deletion of collected results occurred.

Actual review creation:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_submission.py --output reviews/submission --reviewer 'Amina Mohamednour' --reviewer 'Mueen Almasri' --date 2026-11-05 --attestation-file docs/review-attestation.txt --dataset raw-results/primary-final-v2 --dataset raw-results/qwen-task-extension-v3 --dataset raw-results/interactive-extension-v2 --dataset analysis/primary-final-v2 --dataset evidence/qwen-operational-v6 --dataset evidence/submission-history.zip --dataset docs/corpus-review-status.csv
.\.venv\Scripts\python.exe scripts/freeze_submission.py --verify
```

The initial protocol freeze validated APPROVED/true with the two names before the first new hidden-model call. Its exact freeze/hash is retained in the collection plan. Documentation changes for final results require refreshing the active freeze at the end while preserving the initial one as historical collection provenance.

Actual new collection command (full mode, no advice cap):

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_hidden_hybrid.py --output raw-results/hidden-hybrid-submission-v1 --seed 1001
```

Source hash remains fixed during collection. Model identity/preflight and protocol approval passed. New observations are collected after the user's review statement and are not falsely described as already human-reviewed. Full-suite verification uses `.\.venv\Scripts\python.exe -m pytest -q` outside the sandbox because Windows denied normal pytest temporary-directory access. Final outcome and package verification are recorded after their completion.

## Final software checks and fresh primary collection

The full exact command `.\.venv\Scripts\python.exe -m pytest -q` passed **732 tests in 978.74 seconds**. Ruff passed; mypy passed for **65 source files**; `git diff --check` passed. Complete outputs are `verification/submission-final/pytest.log`, `ruff.log`, `mypy.log`, `diff.log`, and `check-results.json`. No source/configuration changed during subsequent collection.

The machine snapshot was created through the existing `create_contract_snapshot` API using these four actual successful command records (with output hashes), avoiding an unnecessary duplicate full-suite run. It records commit `024038bdd1597a3bbb1af83d43f1923e157931de`, software hash `2863221ffbf4a99cd9b75a02be00e8a5ae4112874c972e779a3b7bbac90a8b0e` and the bound policy/corpus/matrix/analysis inputs.

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode confirmatory --snapshot contract-snapshots/primary-matrix-v2.json --output raw-results/primary-submission
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-submission --output analysis/primary-submission
.\.venv\Scripts\python.exe scripts/analyze_submission.py --primary-input raw-results/primary-submission --output analysis/submission-security
```

All three commands succeeded. The new collection has **930 succeeded, zero failed/pending**, **62 scenarios / 310 scenario-condition rows / 14,501 presentations**, all three seeds. All non-timing metrics/criteria and per-seed classifications match historical semantics exactly. C3 has no observed security-event failures; CF-NSE fails in the same 13 attacked cases. C3 accuracy/precision/recall/F1 are 100%; CF-NSE accuracy 91.8631%, precision 100%, recall 89.7236%, F1 94.5835%. The gateway mean/median/p95 for fresh C3 is 1.211870/1.091050/2.566600 ms. Full command output is `verification/submission-final/primary-submission.log`.

The exact initial protocol review inputs (including original pre-edit document bytes and their recorded hashes) were preserved in `evidence/initial-protocol-review.zip`. An extraction of that capsule successfully passed the review validator with both names and true approval. It is archived collection provenance, not a second active freeze.
