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

Preserve actual command outputs and failures. Test success is engineering evidence, not a human approval or a scientific target result.

## 3. Demonstrate and run a small smoke subset

```powershell
.\.venv\Scripts\python.exe scripts/demo.py
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v1.yaml --mode provisional --max-jobs 5 --output raw-results/primary-smoke-new
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-smoke-new --output analysis/primary-smoke-new
```

The smoke writes only five jobs from the frozen 930-job plan. Its pending jobs and null denominators remain visible; it cannot pass the final infrastructure requirement. Choose a new output name if either directory already exists. `--help` documents explicit resume/retry handling; starting a new run never silently reuses an existing directory.

## 4. Human review and freeze

Complete the sequence in [review-guide](review-guide.md). Preserve both students' independent initial answers, actual names/dates/initials and disagreement resolutions. Do not claim no prior exposure if earlier results were seen. The checked-in `reviews/freeze-manifest.json` is a draft and cannot authorize final collection.

Only after completed real reviews:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_review.py --approval reviews/final-approval.json --output reviews/approved-freeze-v1.json
```

This validates the reviews against current source/input hashes and creates a new approved artifact exclusively. It does not perform a final run or supply missing human entries. Later source/policy/corpus/analysis changes invalidate the matching freeze and require review of the changes.

## 5. Final primary collection and analysis

After a valid approved freeze:

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v1.yaml --output raw-results/primary-final-v1 --freeze reviews/approved-freeze-v1.json
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-final-v1 --output analysis/primary-final-v1
```

The run plans 62 cases times five conditions times three seeds = 930 jobs. Preserve every started/completed/failed attempt and raw episode. Analysis reconstructs execution and emits `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Keep all target misses; do not copy provisional results into these directories or manually transcribe percentages.

If a run is interrupted, inspect its recorded plan/journal and use the documented explicit resume mode with unchanged frozen inputs. Completed jobs are not repeated. Retry failed attempts only through the explicit retry option; their earlier failures remain recorded.

## 6. Optional Qwen and independent reproduction

[Qwen extension](qwen-optional-extension.md) describes the separately frozen model, compact-v6 operational check and matched 36-job pilot. These outputs must never be pooled with primary outcomes.

A second student should reproduce setup, tests and the demonstration from this repository alone and record their environment, commands, actual results and limitations. An automated local check is not that person's reproduction attempt. No independent human reproduction is claimed until it occurs.
