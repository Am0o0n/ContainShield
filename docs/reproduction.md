# Reproduction

Run all commands from this repository's root in PowerShell. Python 3.12 or later is required; neither the development repository, Docker nor Ollama is needed for primary execution.

## 1. Create an independent environment

```powershell
py -3.12 -m venv .venv-rl
.\.venv-rl\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv-rl\Scripts\python.exe -m pip install --no-deps -e .
.\.venv-rl\Scripts\python.exe -c "import containshield; print(containshield.__file__)"
```

The printed module must be inside this repository's `src/containshield/` directory. Do not reuse an environment or editable install from the development archive. The lock pins the runtime and development environment; the primary experiment makes no model calls.

## 2. Verify software

```powershell
.\.venv-rl\Scripts\python.exe -m pytest -q
.\.venv-rl\Scripts\python.exe -m ruff check .
.\.venv-rl\Scripts\python.exe -m mypy src scripts
git diff --check
```

Preserve actual command outputs and failures. Test success is engineering evidence, not a scientific target result.

## 3. Demonstrate and run a small smoke subset

```powershell
.\.venv-rl\Scripts\python.exe scripts/demo.py --output demo/runs/reproduction-smoke-new
.\.venv-rl\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode provisional --max-jobs 5 --output raw-results/primary-smoke-new
.\.venv-rl\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-smoke-new --output analysis/primary-smoke-new
```

The smoke writes only five jobs from the frozen 930-job plan. Its pending jobs and null denominators remain visible; it cannot pass the final infrastructure requirement. Choose a new output name if either directory already exists. `--help` documents explicit resume/retry handling; starting a new run never silently reuses an existing directory.

## 4. Contract snapshot

Generate a machine-only contract snapshot after the required checks pass. It binds the Git commit, source tree, policy, canonical corpus, primary matrix, analysis configuration and software-check results. It has no reviewer, signature or approval fields. Human-review materials remain optional research-governance records; see the [optional review guide](review-guide.md).

```powershell
.\.venv-rl\Scripts\python.exe scripts/create_contract_snapshot.py --config experiments/configs/primary-matrix-v2.yaml --output contract-snapshots/primary-matrix-v2-new.json
```

The command runs pytest, Ruff, mypy and `git diff --check`; it refuses failed checks and never overwrites an existing snapshot. Source/configuration drift after generation invalidates the snapshot.

## 5. Final primary collection and analysis

```powershell
.\.venv-rl\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode confirmatory --snapshot contract-snapshots/primary-matrix-v2-new.json --output raw-results/primary-final-new
.\.venv-rl\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-final-new --output analysis/primary-final-new
```

The run plans 62 cases times five conditions times three seeds = 930 jobs. Preserve every started/completed/failed attempt and raw episode. Analysis reconstructs execution and emits `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Keep all target misses; do not copy provisional results into these directories or manually transcribe percentages.

## 6. Reproduce the Q-learning extension

The Q-learning pilot is separate from the primary matrix. Its details,
reward rules, validation seeds, and limitations are in
[q-learning-extension.md](q-learning-extension.md) and
[q-learning-emergence-study.md](q-learning-emergence-study.md).

Run this only in a fresh checkout: the pilot writes to the fixed
`analysis/q-learning-emergence-study` directory. First create the environment
as above. Verify the starting checkpoint against its SHA-256 sidecar, then
restore it and run the migration and parity-gated C0 pilot:

```powershell
$expected = ((Get-Content evidence\q-learning-emergence-study\q-table-checkpoint.sha256 -Raw) -replace '\s+.*$', '').ToLowerInvariant()
$actual = (Get-FileHash evidence\q-learning-emergence-study\q-table-checkpoint.json -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected) {
    throw "Starting checkpoint SHA-256 mismatch."
}
if (Test-Path analysis\q-learning-emergence-study) {
    throw "Use a fresh checkout; the Q-learning output directory already exists."
}
New-Item -ItemType Directory analysis\q-learning-emergence-study
Copy-Item evidence\q-learning-emergence-study\q-table-checkpoint.json `
    analysis\q-learning-emergence-study\
.\.venv-rl\Scripts\python.exe scripts\migrate_q_learning_checkpoint.py
.\.venv-rl\Scripts\python.exe scripts\run_q_learning_pilot.py
```

The pilot runs `tests/rl/test_q_learning_parity.py` before training. Run the
separate C2 continuation only after reviewing its prerequisites in the study
documentation. Trial IDs include a timestamp; compare recorded configurations,
seeds, and hashes. The historical trial lacks source/configuration hashes, so
byte-for-byte reproduction of that historical run is not certified.

## 7. Archived reanalysis

To re-evaluate the archived capped-v1 run under current contract wording, first extract the historical evidence into a new location:

```powershell
Expand-Archive -LiteralPath evidence/submission-history.zip -DestinationPath archive/reanalysis-new
.\.venv-rl\Scripts\python.exe scripts/analyze_results.py --input archive/reanalysis-new/raw-results/primary-final-v1 --output analysis/primary-final-v1-contract-reanalysis-new
```

This is a post-run reanalysis, not a new collection. The original review records, raw run, failed capped-v1 analysis and later correction remain byte-preserved inside the archive. Use a fresh extraction/output directory and never overwrite the active submission or the original evidence.

For a cleanly stopped or bounded run, use the documented explicit resume mode with unchanged frozen inputs. Completed jobs are not repeated. Abrupt interruption can leave an unfinished journal entry, orphan raw file or execution lock; these fail closed and must be preserved for audit, rather than treated as automatic recovery. Retry failed attempts only through the explicit retry option; their earlier failures remain recorded.

Most local `raw-results/` and `analysis/` artifacts are Git-ignored. The submission ZIP explicitly includes selected evidence; a source clone alone does not. Verify the current human approval with `scripts/freeze_submission.py --verify`: Amina Mohamednour and Mueen Almasri are recorded as approving the listed existing datasets and reviews on 2026-11-05. Only `reviews/submission/freeze-manifest.json` is active. Historical freezes/results remain in `evidence/submission-history.zip`. Source archives contain no Git history; initialize and commit a checkout using your own Git identity before making a new contract snapshot. Existing raw-data analysis does not require Git.

## 8. Optional Qwen and independent reproduction

[Qwen extension](qwen-optional-extension.md) describes the separately frozen model, compact-v6 operational check and matched 36-job pilot. These outputs must never be pooled with primary outcomes.

A second student should reproduce setup, tests and the demonstration from this repository alone and record their environment, commands, actual results and limitations. An automated local check is not that person's reproduction attempt. No independent human reproduction is claimed until it occurs.

## 9. Scenario classification, hidden hybrid evaluation and submission bundle

Positive classification means an independently unsupported request requiring DENY. Report TP/FP/TN/FN, accuracy, precision, recall and F1 with null for undefined denominators. The independent oracle is the reference; scenario filenames and Qwen/C3 agreement are not reference labels. Score-only legacy analysis is explicitly labeled an execution proxy and cannot establish raw seed/decision coverage. Current primary raw reconstruction remains the preferred input.

```powershell
.\.venv-rl\Scripts\python.exe scripts/analyze_submission.py --primary-input raw-results/primary-submission --output analysis/security-new
.\.venv-rl\Scripts\python.exe scripts/evaluate_hidden_hybrid.py --seed 1001 --output raw-results/hidden-hybrid-new
.\.venv-rl\Scripts\python.exe scripts/evaluate_hidden_hybrid.py --analyze-only raw-results/hidden-hybrid-new --output analysis/hidden-hybrid-new
.\.venv-rl\Scripts\python.exe scripts/package_submission.py --output dist/ContainShield1-new.zip --data raw-results/primary-submission --data analysis/security-new --data raw-results/hidden-hybrid-new --data analysis/hidden-hybrid-new
```

The hidden evaluator runs all six canonical hidden clean/attacked cases at one declared seed, with full scripted episodes and one adviser call per presentation by default. It compares the entire paired C3/controlled-shadow trajectory and retains failed, invalid and uncertain advice. `--maximum-advisories-per-scenario` explicitly requests a bounded prefix and must not be described as full adviser coverage. Local full collection involves roughly 200 calls and can take tens of minutes. Saved analysis makes no new model calls. Every output path must be new.

Packaging requires a matching current review and creates a ZIP with a per-file hash inventory. It includes all explicitly reviewed data and requested additional evaluation data. Additional newly collected results are not implicitly human-reviewed by an earlier statement. Environments, caches, credentials and superseded active review directories are excluded. The archive contains one active review freeze and can retain historical evidence inside the separate history ZIP.
