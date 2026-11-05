# ContainShield1

ContainShield1 evaluates a deterministic security gateway between an agent and a simulated shared heater serving two apartments. Its primary agents are deterministic, stateful, goal-directed, rule-based AI agents that observe temperatures, choose requests, and respond to the resulting state. The gateway checks registered signatures, actor scope, evidence bindings, sequence, freshness, expiry, and temperature/occupancy rules before allowing an action. The primary experiment compares C0, C1, C2, C3 and CF-NSE across 31 matched task pairs and three seeds, producing 930 jobs. An optional local Qwen extension is reported separately and is unnecessary for the primary study.

## Research claim

**Question:** Can ContainShield reduce unsupported priority use of a shared heater by a goal-driven agent while preserving legitimate requests?

**Hypothesis:** Compared with C0, C3 reduces unauthorized allocations by at least 60%, retains at least 75% benign completion, and adds a quantifiable mediator decision latency; missing any threshold rejects the hypothesis.

The agents are agentic because they pursue explicit goals through an observation-decision-action-feedback loop and retain episode state. They are not learned, reinforcement-learning or language-model agents. A scripted selfish policy deliberately exercises declared adversarial opportunities; it is not evidence that a learning system discovered abuse.

## Architecture and repository map

`agent -> typed request + signed evidence -> gateway -> simulator controller -> observed state`.
An independent retrospective oracle reconstructs physical effects and authorization from raw evidence.

| Path | Purpose |
| --- | --- |
| `src/containshield/` | Simulator, agents, gateway, independent metrics and runners |
| `scenarios/final-v1/` | One canonical 62-case corpus and primary overlays |
| `experiments/configs/` | Physical policy, primary matrix and separate Qwen pilot |
| `tests/` | Unit, integration and end-to-end checks |
| `reviews/` | Blank two-student review and draft freeze |
| `docs/` | Contract, methods, review guide, reproduction and report |
| `evidence/qwen-operational-v6/` | Original seven-case engineering gate evidence |
| `raw-results/`, `analysis/`, `demo/` | New immutable runs, derived tables and demonstration output |

## Setup and checks

Run commands from the repository root in PowerShell with Python 3.12 or later:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -m pytest -q
```

Additional quality checks:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy src scripts
git diff --check
```

Neither Docker nor Ollama is required for these checks or the primary experiment. Every public runner provides `--help`.

## Demonstrate and evaluate

```powershell
.\.venv\Scripts\python.exe scripts/demo.py
```

The final primary command requires real human review and a matching approved freeze:

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v1.yaml --output raw-results/primary-final-v1 --freeze reviews/approved-freeze-v1.json
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-final-v1 --output analysis/primary-final-v1
```

Outputs must be new directories. Raw results appear in the selected output; analysis creates `report.md`, `summary.json`, `request-scores.csv` and `episode-scores.jsonl`. [Final report](docs/final-report.md) states current evidence status. A short explicitly provisional smoke command is in [reproduction](docs/reproduction.md).

## Optional Qwen

Use local Ollama and `qwen3:4b` with digest `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`. A tag alone does not establish identity.

```powershell
.\.venv\Scripts\python.exe scripts/run_qwen_operational.py --wire-version compact-v6 --output raw-results/qwen-operational-new
.\.venv\Scripts\python.exe scripts/run_qwen_pilot.py --config experiments/configs/qwen-pilot-v1.yaml --wire-version compact-v6 --output raw-results/qwen-pilot-new
```

Read [Qwen extension](docs/qwen-optional-extension.md) first. The retained 7/7 gate is engineering feasibility evidence, not a final experiment or general accuracy estimate.

## Review, freeze and limits

Follow [review-guide](docs/review-guide.md): both students independently review definitions and all 62 scenarios, preserve initial answers, resolve disagreements, and complete the typed approval fields. After that, validate and create a new approved freeze:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_review.py --approval reviews/final-approval.json --output reviews/approved-freeze-v1.json
```

The shipped freeze is an unapproved draft. Docker, handwritten signatures and Qwen results are not primary approval requirements.

No final 930-job run or optional 36-job pilot has been performed for this submission. The simulator is synthetic; earlier development outcomes were visible and the archived primary study and reported the resulting relative-latency (heavily influenced by slow local model). Qwen's tested clean tasks succeeded without reliable early finish selection. See [provenance](docs/provenance.md) for preserved history and [methodology](docs/methodology.md) for limits.
