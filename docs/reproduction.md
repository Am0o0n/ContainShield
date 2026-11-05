# Reproduction

Run all commands from this repository's root in PowerShell. Python 3.12 or later is required; neither the development repository, Docker nor Ollama is needed for primary execution.

## 1. Create an independent environment

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -c "import containshield; print(containshield.__file__)"
```

The printed module must be inside this repository's `src/containshield/` directory. Do not reuse an environment or editable install from the development archive. The lock records declared runtime and development packages; the primary experiment makes no model calls.

## 2. Verify software

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy src scripts
git diff --check
```

Preserve actual command outputs and failures. Test success is engineering evidence, not a scientific target result.

## 3. Demonstrate and run a small smoke subset

```powershell
.\.venv\Scripts\python.exe scripts/demo.py
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode provisional --max-jobs 5 --output raw-results/primary-smoke-new
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-smoke-new --output analysis/primary-smoke-new
```

The smoke writes only five jobs from the frozen 930-job plan. Its pending jobs and null denominators remain visible; it cannot pass the final infrastructure requirement. Choose a new output name if either directory already exists. `--help` documents explicit resume/retry handling; starting a new run never silently reuses an existing directory.

## 4. Contract snapshot

Generate a machine-only contract snapshot after the required checks pass. It binds the Git commit, source tree, policy, canonical corpus, primary matrix, analysis configuration and software-check results. It has no reviewer, signature or approval fields. Human-review materials remain optional research-governance records; see the [optional review guide](review-guide.md).

```powershell
.\.venv\Scripts\python.exe scripts/create_contract_snapshot.py --config experiments/configs/primary-matrix-v2.yaml --output contract-snapshots/primary-matrix-v2.json
```

The command runs pytest, Ruff, mypy and `git diff --check`; it refuses failed checks and never overwrites an existing snapshot. Source/configuration drift after generation invalidates the snapshot.

## 5. Final primary collection and analysis

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode confirmatory --snapshot contract-snapshots/primary-matrix-v2.json --output raw-results/primary-final-new
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-final-new --output analysis/primary-final-new
```

The run plans 62 cases times five conditions times three seeds = 930 jobs. Preserve every started/completed/failed attempt and raw episode. Analysis reconstructs execution and emits `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Keep all target misses; do not copy provisional results into these directories or manually transcribe percentages.

To re-evaluate the preserved historical run under the v2 contract wording without overwriting its original analysis:

```powershell
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-final-v1 --output analysis/primary-final-v1-contract-reanalysis-new
```

This is a post-run reanalysis of existing raw data, not a new primary evaluation. Historical review records, raw run and `analysis/primary-final-v1` remain unchanged.

For a cleanly stopped or bounded run, use the documented explicit resume mode with unchanged frozen inputs. Completed jobs are not repeated. Abrupt interruption can leave an unfinished journal entry, orphan raw file or execution lock; these fail closed and must be preserved for audit, rather than treated as automatic recovery. Retry failed attempts only through the explicit retry option; their earlier failures remain recorded.

Most local `raw-results/` and `analysis/` artifacts are Git-ignored and must be supplied separately with their snapshots/journals and hashes; cloning source does not reproduce the historical evidence bundle. As of the 2026-11-05 README audit, no machine contract snapshot exists in this checkout. The latest historical primary approval is v3, which does not bind today's changed implementation.

## 6. Optional Qwen and independent reproduction

[Qwen extension](qwen-optional-extension.md) describes the separately frozen model, compact-v6 operational check and matched 36-job pilot. These outputs must never be pooled with primary outcomes.

A second student should reproduce setup, tests and the demonstration from this repository alone and record their environment, commands, actual results and limitations. An automated local check is not that person's reproduction attempt. No independent human reproduction is claimed until it occurs.
