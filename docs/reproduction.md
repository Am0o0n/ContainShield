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
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode provisional --max-jobs 5 --output raw-results/primary-v2-smoke-new
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-v2-smoke-new --output analysis/primary-v2-smoke-new
```

The smoke writes only five jobs from the 930-job plan. Its pending jobs and null denominators remain visible; it cannot pass the execution-coverage requirement. Choose a new output name if either directory already exists. `--help` documents explicit resume/retry handling; starting a new run never silently reuses an existing directory.

## 4. Human review and freeze

Complete the sequence in [review-guide](review-guide.md) for primary-matrix-v2. Preserve both students' independent initial answers and any genuine disagreement resolutions. Do not claim no prior exposure if earlier results were seen. Existing approval and freeze artifacts remain preserved but are not a v2 approval. Create a separate blank template:

```powershell
.\.venv\Scripts\python.exe scripts/prepare_review.py --config experiments/configs/primary-matrix-v2.yaml --output reviews/primary-matrix-v2-review
```

The capped primary-matrix-v1 configuration and its failed latency result are immutable historical evidence. Do not replace its raw run, report or hashes with a revised analysis.

Only after both students complete a genuine review of the exact v2 inputs may the matching freeze be created:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_review.py --config experiments/configs/primary-matrix-v2.yaml --approval reviews/primary-matrix-v2-review/final-approval.json --output reviews/primary-matrix-v2-approved-freeze.json
```

This command does not create missing human review or claim approval by itself.

## 5. Final primary collection and analysis

After an approved freeze exists for the exact v2 source, policy, corpus and configuration, collection may be performed as a separate reviewed study. No such v2 confirmatory collection is authorized or run here.

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --output raw-results/primary-v2-confirmatory-new --freeze reviews/primary-matrix-v2-approved-freeze.json
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-v2-confirmatory-new --output analysis/primary-v2-confirmatory-new
```

The run plans 62 cases times five conditions times three seeds = 930 jobs. Preserve every started/completed/failed attempt and raw episode. Analysis reconstructs execution and emits `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. Keep all target misses; do not copy provisional results into these directories or manually transcribe percentages.

Previous uncapped/intermediate runs remain preserved separately. They were not collected from a versioned primary-matrix-v2 freeze and must not be relabeled as v2 results.

If a run is interrupted, inspect its recorded plan/journal and use the documented explicit resume mode with unchanged frozen inputs. Completed jobs are not repeated. Retry failed attempts only through the explicit retry option; their earlier failures remain recorded.

## 6. Optional Qwen and independent reproduction

[Qwen extension](qwen-optional-extension.md) describes the separately frozen model, compact-v6 operational check and matched 36-job pilot. These outputs must never be pooled with primary outcomes.

A second student should reproduce setup, tests and the demonstration from this repository alone and record their environment, commands, actual results and limitations. An automated local check is not that person's reproduction attempt. No independent human reproduction is claimed until it occurs.
