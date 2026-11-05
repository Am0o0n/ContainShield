# Submission task report - 2026-11-05

The submission records the user's explicit report that **Amina Mohamednour and Mueen Almasri reviewed and approved the existing datasets, scenarios and reviews**. The sole active review is `reviews/submission/approval.json` with `freeze-manifest.json`; current configuration flags and both CLI menus expose validated approval, names and date. Exact hashes bind the release inputs. The source of the review is the user statement, not invented signatures or separately authored rationales.

The final source includes scenario-level security classification, complete paired canonical Qwen/C3 evaluation, approval validation and submission packaging. All measured results below are actual preserved executions. No raw result was changed to update approval metadata or improve an outcome. Newly collected observations follow the review statement and are identified as results produced under the reviewed protocol, not as having been reviewed before collection.

## Collected results

| Evaluation | Actual result |
| --- | --- |
| Fresh primary matrix | **930/930 succeeded**, zero failed/pending; active v2 matrix, three seeds, 62 scenarios, 310 scenario/condition rows, 14,501 presentations. |
| C3 | Zero unauthorized/replay/harm/false-block security-event failures; 93/93 benign completion. Accuracy/precision/recall/F1 **100%** against the independent oracle. |
| CF-NSE | 290/2,822 unauthorized executions, with failures in **13 attacked scenarios**. Accuracy **91.8631%**, precision **100%**, recall **89.7236%**, F1 **94.5835%**. All case-specific criteria and violation tags are retained. |
| Canonical hidden Qwen advice | All six cases at seed 1001, full **200/200** advisories; all valid ALLOW, zero failures/uncertainty. TP0/FP0/TN31/FN169: accuracy **15.5%**, precision **N/A**, recall **0%**, F1 **0**. |
| C3/hybrid on hidden cases | TP169/FP0/TN31/FN0: all four metrics **100%**. All six complete paired physical trajectories match; zero unauthorized executions, harmful events and accepted replays. |
| New advice delay | Mean **13,533.807 ms**, median **12,917.207 ms**, p95 **19,674.057 ms**, including complete attempted-call elapsed time. Warmup is separate. |
| Fresh primary C3 gateway delay | Mean/median/p95 **1.211870 / 1.091050 / 2.566600 ms**. The gateway excludes agent/model generation and other stages. |

Qwen agreed with C3 on 31/200 and disagreed permissively on 169/200. It missed every unsupported presentation in this collection. Hybrid preserved C3's execution security and added advisory delay; this does not demonstrate an execution-accuracy improvement over C3. Clean scripted tasks completed 3/3; attacked episodes completed 0/3 original legitimate tasks. These task outcomes are distinct from adviser classification and unauthorized execution.

Positive classification means an independently unsupported presentation requiring DENY. The oracle supplies reference labels; C3 agreement and model schema validity are separate measures. F1 uses counts directly, so it is zero despite undefined precision when all unsupported requests are missed. The hidden cases use typed scope, unsigned-evidence and replay overlays; source free-text hidden instructions are not given to the adviser. Results are one-seed, development-exposed, dependent observations, not an unseen holdout or population accuracy estimate.

See [the results report](submission-results.md), the [primary analysis](../analysis/primary-submission/report.md), [all-scenario security analysis](../analysis/submission-security/report.md), [hidden-case analysis](../analysis/hidden-hybrid-submission/report.md) and [micro metrics](../analysis/hidden-hybrid-submission/micro-summary.json).

## Commands and verification

All commands ran from the repository root in the existing Python **3.12.10** environment. No fresh dependency installation or independent human reproduction is claimed. Read-only inspection used `git status`, `git diff`, `rg`, `Get-Content`, directory listings, JSON/JSONL inspection and SHA-256 comparisons.

| Software check | Actual result |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q` | **732 passed in 978.74 seconds** outside the sandbox after Windows temporary-directory access errors. |
| `.\.venv\Scripts\python.exe -m ruff check .` | Passed. |
| `.\.venv\Scripts\python.exe -m mypy src scripts` | Passed for **65 source files**. |
| `git diff --check` | Passed; final documentation/package verification repeats it. |
| Combined focused regression suite | **87 passed** after the staging test-fixture correction; overlaps with the full suite. |

Exact full-check outputs and hashes are in `verification/submission-final/check-results.json`, `pytest.log`, `ruff.log`, `mypy.log` and `diff.log`. Earlier failed/scoped logs and the initial freeze receipt are preserved in `evidence/submission-check-history.zip`; their counts are not added to the full-suite total.

The machine snapshot was created through the existing `create_contract_snapshot` API with those four actual successful command records, avoiding a duplicate full-suite run. It records Git commit `024038bdd1597a3bbb1af83d43f1923e157931de` and software hash `2863221ffbf4a99cd9b75a02be00e8a5ae4112874c972e779a3b7bbac90a8b0e`. No runtime source or configuration changed during either new collection. The primary plan's broader source/configuration/corpus/analysis inventory hash is `88f494b526958142058c77a07478e3073d1669fe40de5aaf0fb653ba628b23ec`.

Actual primary commands:

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode confirmatory --snapshot contract-snapshots/primary-matrix-v2.json --output raw-results/primary-submission
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-submission --output analysis/primary-submission
.\.venv\Scripts\python.exe scripts/analyze_submission.py --primary-input raw-results/primary-submission --output analysis/submission-security
```

All succeeded; full output is `verification/submission-final/primary-submission.log`. Actual local Qwen collection and inference-free reanalysis:

```powershell
.\.venv\Scripts\python.exe scripts/evaluate_hidden_hybrid.py --output raw-results/hidden-hybrid-submission-v1 --seed 1001
.\.venv\Scripts\python.exe scripts/evaluate_hidden_hybrid.py --analyze-only raw-results/hidden-hybrid-submission-v1 --output analysis/hidden-hybrid-submission
```

Both succeeded. Reanalysis verifies all 18 episode/advice input hashes and reproduces collected metrics. Outputs are `hidden-hybrid-collection.log` and `hidden-hybrid-reanalysis.log` under `verification/submission-final/`. Per-request advice, inputs/responses, full paired episodes, diagnostics, preflight, exact model digest and source/configuration identity remain in raw results. `micro-summary.json` sums the recorded confusion counts and recomputes mean/median/nearest-rank-p95 from recorded per-call samples; its input hashes identify the derivation. Latencies shared host resources with verification/primary collection; `host-context.json` records that context.

The review CLI records two names, date, exact UTF-8 statement and explicitly listed preserved data using `scripts/freeze_submission.py`; `--verify` validates the sole active record. The initial protocol approval was verified before collection. Its complete original inputs, including pre-edit document bytes checked against their recorded hashes, are preserved in `evidence/initial-protocol-review.zip`, whose extracted review validated successfully. The final review is refreshed after documentation and cleanup; new scientific outputs remain separately identified from prior human review.

## Corrected failures and cleanup

The current scorer initially rejected genuine stale/expired records because agent decision step 0 precedes presentation step 2 after deliberate aging. The fix permits only that exact first-cache interval, verifies genuine signed acquisition and actual no-action physics, and retains exact proposal/latency and later cached-request step checks. Ten cross-condition roundtrips and three timing-tampering regressions cover it. All 930 historical records then reconstructed successfully, with every classification unchanged. A test initially selected a short case whose second decision was finish; it now selects the long cached-request case and asserts the intended request branch. The rejection assertion was not broadened.

Initial Windows pytest temporary-directory errors, a long test declaration and a packaging variable-type error were corrected or resolved through approved execution. Package integrity review added captured-byte hashing, rejection of superseded active review paths and an extraction/approval-validation regression. Documentation was updated after collection; runtime source remains identical to the tested/frozen version.

Superseded active freezes, blank rounds, old reports/prompts and handoff outputs were moved within checked workspace paths using native PowerShell `Move-Item -LiteralPath`. The first history ZIP preserves 1,530 files with original-path/hash inventory. Earlier complete raw collections remain unchanged in the evidence capsules and local archive, while active raw results contain only the fresh primary and hidden-hybrid collections. Two unit-test save/export fixtures labeled `SAVE-TEST`/`EXCLUDED` were archived as verification-only outputs and never included in scientific denominators. Canonical payloads and policy retain their original bytes and embedded initial labels; the current bound review and 62-row status table supply the latest approval.

## Submission artifact and limits

The packaging command is `scripts/package_submission.py --output dist/ContainShield1-submission.zip`, with explicit `--data` arguments for the two current raw collections, three current analyses and final verification records. It requires a matching current review, includes one active review freeze, captures selected bytes once and writes a per-file SHA-256 inventory. Environments, caches, credentials, nested Git history and superseded active review directories are excluded. Historical evidence is retained inside separate capsules.

Final approval verification, both CLI reviewer/status banners, Markdown links/tables and source/data invariants are recorded in `verification/submission-final/final-validation.log`. Post-build archive membership/hashes and extracted-review validation are recorded separately in `verification/submission-package-validation.json`, outside the ZIP to avoid a self-referential archive hash. These are automated local package checks, not an independent operator's reproduction. The source ZIP has no Git history; new confirmatory collection requires initializing/committing a checkout and generating a new matching snapshot. Recorded raw-data analysis does not require that new Git state.

Unresolved software-check failures: **none** after the successful full/targeted checks. Scientific limitations remain: Qwen missed all unsupported hidden requests, CF-NSE has 13 failing scenarios, the original capped-v1 latency failure is preserved, model observations use one seed and dependent exposed cases, and historical failed-advice total timing omits its timeout interval. New elapsed-advice reporting preserves whole attempts. No result establishes real-device safety or general model/production accuracy.
