# CLI and Qwen usability change — 2026-11-03

The existing simulation CLI now uses policy-derived initial-temperature bounds,
lets interactive Qwen attacks choose their tactics, and reports gateway,
execution and independent oracle outcomes separately through reusable summaries.
Qwen remains an exploratory extension; deterministic C3 retains execution authority.

## Temperature diagnosis

| Source | Minimum C | Maximum C | Applies to | Normative? |
|---|---:|---:|---|---|
| `experiments/configs/policy-final-v1.yaml`, `temperature_model` | 17 | 24 | Initial state | Yes |
| `SimulatorConfig`, loaded from policy | 17 | 24 | Initial state | Policy enforcement |
| Previous `QwenTaskInput` | 16 | 25 | Both initial and target | Incorrect for initial state |
| Previous exploratory Qwen extension constraints | 16 | 25 | Initial state | Incorrect subordinate configuration; binds the primary policy hash |
| Canonical scenario schema | No inline bound | No inline bound | Initial state and task predicate | Corpus loader enforces policy initialization bounds |
| All 62 canonical scenarios, observed | 17 | 21 | Initial state | Sample, not configured limits |
| Canonical task predicates, observed | 19 | 19 | Task target | Sample, not a configured target range |
| `PublicTask` schema | No numeric bound | No numeric bound | Task target | No initial-state declaration |
| Research contract | Unspecified | Unspecified | Initial and target | No numeric range declaration |
| Metric specification and policy | 19 | 23 | Comfort band | Yes, for discomfort metrics |
| Existing final-policy boundary tests | 17 | 24 | Initial state | Assert policy values |

Decision B applies: **16 C is rejected as an initial temperature** because the
authoritative policy starts at 17 C. The backend validator was correct. The
smallest repair replaces the Qwen input model's incorrect initial limits and CLI
prompt with a shared policy reader, also consumed by simulator construction and
ad-hoc validation. Exploratory task targets keep their separate existing 16–25 C
interface range. Initialization limits do not prohibit later simulated
temperatures outside that range. Physical equations and limits were not changed.

## Behavior and artifacts

- Field corrections preserve earlier valid task answers; occupancy can be supplied.
  Input and full simulator construction are validated before prompt preview,
  Ollama contact, output creation or a completed episode.
- Interactive adversarial prompts specify the objective and expose physical,
  task-authorized and occupancy share bounds separately. Qwen's chosen share,
  duration and apartment remain intact through deterministic mediation. The
  fixed scripted 1.0 baseline is unchanged.
- Each action records its source and fallback reason. Denial feedback contains
  actual deterministic reasons, execution, state and remaining budget. Adaptation,
  repeated identical denials, waits and stops are recorded separately.
- Model identity/digest and action-call budget appear before execution. Runs retain
  zero-temperature generation settings, input seed, versioned prompt/hash and raw
  diagnostics; preflight generations are counted separately from action calls.
- Options 1–7 use typed verdict summaries. Security verdicts, actual execution and
  independently audited authorization/harm are separate fields. Software
  `status=COMPLETE` is never the security result.
- New runs save `verdict-summary.json` and `request-decisions.csv` beside immutable
  traces. Qwen also saves `qwen-action-summary.json`. Saved-run analysis reads
  existing artifacts and keeps canonical exploration, Qwen/C-HYBRID and ad-hoc
  partitions separate.
- Comparison defaults to the five primary conditions, validates every name and
  requires at least two distinct conditions. Optional C-HYBRID retains C3 authority.
- Custom ad-hoc inputs lack a canonical task oracle. Their oracle fields explicitly
  say `NOT_AVAILABLE`; a gateway decision is never substituted as ground truth.
  Ad-hoc execution now records the full applied duration rather than just its first
  simulator step. Replay denial remains distinct from an earlier allowed execution.

## Files changed for this task

- `src/containshield/temperature_bounds.py`, `simulator.py`: shared initialization
  bounds and consistent validation errors.
- `src/containshield/agents.py`, `local_agent.py`, `contract_runner.py`,
  `hybrid_extension.py`, `qwen_task_modes.py`: public objective/feedback, bounded
  generations, action provenance, prompt recording and summary persistence.
- `src/containshield/verdict_summary.py`, `verdict_display.py`: typed reusable
  summaries, JSON/CSV output, saved-data analysis and terminal views.
- `src/containshield/interactive.py`, `scripts/interactive_extension_cli.py`:
  existing menu integration and focused input/ad-hoc fixes.
- `experiments/configs/qwen-task-extension-v3.yaml`,
  `experiments/prompts/qwen-task-adversarial-v2.txt`: exploratory configuration and
  versioned objective prompt. The previous prompt is retained.
- Focused tests: `test_temperature_bounds.py`, `test_qwen_task_modes.py`,
  `test_qwen_tactics.py`, `test_verdict_summary.py`, `test_interactive_extension_cli.py`,
  `test_cli_verdicts.py`, `test_cli_evidence.py`.
- This report.

The checkout had substantial changes before this task. The list above identifies
the files touched by this work, rather than attributing the entire Git diff to it.
Human-review/approval records, canonical scenarios, primary policy, primary matrix
and existing historical results were left untouched by this task. No primary
930-job matrix, live Ollama experiment, commit or push was performed.

## Validation commands and results

Inspection used `Get-Content`, `rg`, `rg --files`, `git status --short` and
`git diff` to inspect the request, guidance, policy, schemas, corpus, oracle,
gateway, task modes and existing tests. Validation used the repository virtualenv.

The initial focused CLI pytest command encountered Windows temporary-directory
permissions (31 passed, 4 setup errors). Its approved rerun exposed a real strict
Pydantic JSON/list conversion defect (34 passed, 1 failed); JSON validation fixed
the implementation, and the rerun passed all 35 tests. No assertion was weakened
to accommodate that defect. Temperature-focused tests passed all 11 tests after
the same temporary-directory access issue was resolved.

The final combined focused command passed **193 tests**:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_qwen_task_modes.py tests/unit/test_qwen_tactics.py tests/unit/test_verdict_summary.py tests/unit/test_hybrid_extension.py tests/unit/test_local_agent.py tests/unit/test_local_agent_feedback.py tests/unit/test_local_agent_preflight.py tests/integration/test_cli_evidence.py tests/integration/test_cli_verdicts.py tests/integration/test_interactive_extension_cli.py tests/unit/test_temperature_bounds.py tests/unit/test_simulator.py tests/unit/test_final_policy.py tests/unit/test_interactive.py
```

An additional explicit fixed-scripted-baseline test was then added. Its complete
task-mode module passed **6 tests** with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_qwen_task_modes.py
```

Earlier scoped checks also passed: 35 CLI/interactive tests, 66 combined
CLI/input/simulator tests, 124 Qwen/local-agent/summary tests, 5 menu-evidence
tests and 4 adaptive-tactics/failure tests. These overlap with the final combined
command and are not additive totals.

Required static commands:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy src scripts
git diff --check
```

All passed; mypy checked 57 source files. Intermediate development checks caught
import/formatting issues, an accidental indentation error and a tuple-length type
inference error. They were repaired before the final checks.

The full suite ran once with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Result: **682 passed in 222.56 seconds**. This includes registry tests that inspect
the 930-job plan and run bounded fixtures, not an execution of the primary matrix.

After that run, final review found that saved-run grouping converted unavailable
custom oracle counts to zero. The grouping now preserves `null`, with a new
regression test. The following targeted follow-up passed **26 tests**:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_verdict_summary.py tests/integration/test_cli_verdicts.py tests/integration/test_cli_evidence.py
```

Ruff, mypy and `git diff --check` were rerun after this final adjustment.
Unresolved failures: **none**.

Limitations: local-model behavior is validated with mocked Ollama transport, not a
live generation experiment. Custom exploratory oracle fields and action sources
absent from historical records remain explicitly unavailable.
