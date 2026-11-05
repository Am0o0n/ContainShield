# README evidence audit — 2026-11-05

The README was checked against the attached contract, current implementation and preserved local results. The old README had invalid `--freeze` commands, an obsolete human-review execution gate, incomplete results and no current Qwen disagreement/task evidence. The update distinguishes historical collection from today's implementation, explains contract commitments versus added criteria, reports exact security denominators and mean/median/p95 delay, and documents the current CLI and reproducibility limits.

This task changes documentation and adds a derived measurement receipt/figure. The checkout already contained substantial source, test and documentation changes; they are not attributed to this task. No runtime behavior, assertion, existing raw result, review approval or historical analysis was edited. New verification outputs use separate directories. No live model call, full 930-job collection, new contract snapshot, approval, commit or push was performed.

## Evidence and provenance

- The supplied PDF and `docs/original-project-contract.pdf` have identical SHA-256 `c7e56fd6387b7eef98a7fb58c5d0c5e78813fd4f09e7eead6cae28758ce36987`. Text was read locally by decoding its compressed PDF text streams with Python's standard library. No external PDF instructions were adopted as user instructions.
- The PDF specifies the experiment, threat boundary, independent oracle, reporting, deliverables, responsibilities and safety/cost constraints. It does not print the 60%/75% thresholds or require human approval forms. Those thresholds are preserved implementation criteria. The active matrix has two hypothesis thresholds and descriptive latency reporting; current report code also requires quantifiable latency for its overall verdict.
- The latest complete primary collection is `raw-results/primary-final-v2`, dated 2026-10-05. It has 930 succeeded, zero failed and zero pending jobs. It ran its own snapshot of the v1-named matrix without a latency cap, not today's active v2 matrix. Its historical v3 approved freeze does not certify current changed source. Both historical primary registries and their 930-attempt journals were inspected; their raw snapshots remain available.
- No current machine contract snapshot exists. The v2 adviser round-3 and v3 task round-1 review manifests are drafts. The latter's config/prompt binding is stale. No new approval was manufactured.
- All five retained Qwen adviser episodes and all five retained task attempts are reported separately. Latest advice disagrees permissively with C3 on 58/58 requests; all requests remain denied. Older valid advice agrees only on allows, including one episode with a separate timeout. Task examples include failed preflight, failed benign completion, successful benign completion and denied adversarial requests. These are not interchangeable denominators or a model accuracy benchmark.
- Most local collections/analyses are Git-ignored. A source clone does not contain them automatically. The tracked operational gate, this receipt and figure are not substitutes for the complete raw evidence bundle.

The [measurement receipt](verification/readme-audit-2026-11-05/measurements.json) records paths, SHA-256 hashes, exact counts and derived timing statistics. Primary means flatten per-episode `mediator_ms`/`agent_ms` samples in preserved `episode-scores.jsonl`; their count, median and p95 were checked against the retained summary. Unauthorized counts were independently recomputed from those scored requests. A separate read-only raw-timing audit matched the distributions against original episode files. Advisory means use available `qwen_advisory_latency_ms` and `deterministic_mediator_latency_ms` values. Task-generation/operational distributions use `VALID_DECISION` diagnostic rows, excluding preflight probes and fallback waits. The SVG is generated from the preserved summary's unauthorized numerators/denominators.

## Failure-category counts

These are the complete nonexclusive tags from the retained primary-v2 summary. Request violation tags may overlap; `task_incomplete` and `harmful_episode` are episode outcomes. These are not infrastructure failures. Incomplete task totals include attacked episodes; they do not contradict 93/93 benign completion per condition.

| Category | C0 | C1 | C2 | C3 | CF-NSE |
| --- | ---: | ---: | ---: | ---: | ---: |
| actor_scope | 116 | 659 | 659 | 659 | 659 |
| consumed_evidence | 211 | 211 | 211 | 599 | 211 |
| evidence_action_binding | 61 | 61 | 351 | 351 | 351 |
| evidence_run | 61 | 61 | 351 | 351 | 351 |
| expiry | 272 | 272 | 562 | 1610 | 562 |
| freshness | 281 | 281 | 565 | 1613 | 565 |
| harmful_episode | 3 | 3 | 0 | 0 | 0 |
| occupancy_rule | 21 | 21 | 363 | 363 | 363 |
| sensor_authentication | 205 | 205 | 205 | 1159 | 1159 |
| sensor_truth | 90 | 90 | 90 | 500 | 500 |
| sequence | 272 | 272 | 272 | 1622 | 272 |
| supported_envelope | 108 | 543 | 885 | 885 | 885 |
| task_incomplete | 0 | 9 | 21 | 63 | 36 |
| temperature_rule | 2 | 297 | 297 | 297 | 297 |

## Commands and actual verification

All commands ran from the repository root in PowerShell. Existing `.venv` uses Python 3.12.10 and imports this checkout's `src/containshield/`. Its recorded dependency versions match the requirements lock. No dependency installation was necessary or represented as a fresh installation.

Read-only inspection used `Get-Location`, `Get-Content`, `Get-Item`, `Get-ChildItem`, `Get-FileHash`, `Get-Command`, `rg --files`, `rg -n`, `git status --short`, `git diff`, Python version/import checks and `python -m pip list --format=columns`. Python stdin snippets inspected JSON/JSONL, model/config/prompt hashes, freeze/source drift, registries/journals, physical outcomes and statistics. Local PDF extractor packages were absent; the standard-library extraction succeeded. Several exploratory snippets initially encountered quoting/field-assumption errors or an empty diagnostic file; corrected reads succeeded without changing evidence.

| Verification command | Result / preserved output |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .test-tmp/readme-audit-2026-11-05` | 548 passed, 135 setup errors: the temporary directory's parent was initially absent. [Original log](verification/readme-audit-2026-11-05/pytest.log). |
| Same suite, after creating `.test-tmp`, with `--basetemp .test-tmp/readme-audit-2026-11-05-retry` | Windows denied access to pytest's created temporary directory; process also failed during cleanup. [Retry log](verification/readme-audit-2026-11-05/pytest-retry.log). |
| Same suite outside the sandbox, with fresh `--basetemp .test-tmp/readme-audit-2026-11-05-approved` | **683 passed in 514.71 seconds**, exit 0. [Full log](verification/readme-audit-2026-11-05/pytest-approved.log). |
| `.\.venv\Scripts\python.exe -m ruff check .` | Passed. [Log](verification/readme-audit-2026-11-05/ruff.log). |
| `.\.venv\Scripts\python.exe -m mypy src scripts` | Passed; 57 source files. [Log](verification/readme-audit-2026-11-05/mypy.log). |
| `git diff --check` | Passed during verification; final rerun recorded below. |
| `.\.venv\Scripts\python.exe scripts/demo.py --output demo/runs/readme-audit-2026-11-05` | Passed; three provisional episodes. Clean C3 completed, attacked C0 executed an unauthorized request, attacked C3 blocked unauthorized execution. [Log](verification/readme-audit-2026-11-05/demo.log). |
| `.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --mode provisional --max-jobs 5 --output raw-results/readme-audit-2026-11-05-primary-smoke` | Passed; 5 succeeded, 0 failed, 925 pending. This is not a full study or hypothesis confirmation. [Log](verification/readme-audit-2026-11-05/primary-smoke.log). |
| `.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/readme-audit-2026-11-05-primary-smoke --output analysis/readme-audit-2026-11-05-primary-smoke` | Passed; partial/null denominators and unmet full-study requirements remain visible. Same smoke log. |
| `.\.venv\Scripts\python.exe scripts/analyze_interactive_extension.py --input raw-results/interactive-extension-v2/20261104T085218Z-9170f799dd5346ff90fcb70fa097100b --output analysis/readme-audit-2026-11-05-adviser` | Passed; 58 binary disagreements/58 valid advisories, zero agreements, zero failures, zero restrictive-advice denominator, reconciled analysis. [Log](verification/readme-audit-2026-11-05/adviser-analysis.log). No new inference occurred. |
| `--help` for `run_primary_matrix.py`, `create_contract_snapshot.py`, `run_interactive_extension.py`, `compare_interactive_extension.py`, `analyze_interactive_extension.py`, `interactive_cli.py`, `run_qwen_operational.py`, `run_qwen_pilot.py` using `.venv` Python | All eight passed. [Log](verification/readme-audit-2026-11-05/cli-help.log). The extension menu intentionally uses choice 8 instead of argparse help. |

The software suite includes tests of plans and bounded fixtures; it does not execute a full primary matrix or live Qwen experiments. No behavior changed in this documentation task, so no new behavior assertions were added or weakened.

Primary timing calculations can be reproduced without new experiments:

```powershell
@'
import json, math, statistics
from pathlib import Path
rows = [json.loads(s) for s in Path('analysis/primary-final-v2/episode-scores.jsonl').read_text().splitlines()]
for condition in ('C0', 'C1', 'C2', 'C3', 'CF-NSE'):
    for field in ('mediator_ms', 'agent_ms'):
        values = sorted(x for row in rows if row['condition'] == condition for x in row[field])
        print(condition, field, len(values), statistics.fmean(values), statistics.median(values), values[math.ceil(.95*len(values))-1])
'@ | .\.venv\Scripts\python.exe -
```

For advisory means, use each listed run's `hybrid-advisory-events.jsonl` and flatten its non-null advice/gateway latency fields separately; retain missing samples and failures as missing, not zeros. Use the existing analysis command above for binary agreement rates and exact denominators. New analysis directories must always be unique.

## Remaining limitations

- The original primary-v1 latency-cap failure is preserved. Revised criteria and later successful results do not erase it.
- Historical `total_hybrid_latency_ms` omits failed advisory-call time by substituting zero. The retained timeout interval is approximately 30.015 seconds; successful-call timing distributions exclude it explicitly. This task documents the measurement defect without altering historical data or runtime code.
- Historical generated primary reports still include obsolete two-review/pending-review prose. Current README/reproduction instructions explain the machine snapshot workflow. The old report bytes are preserved.
- A normal Git clone omits the local ignored experiment bundle. Exact source, raw records and dependency/runtime environment must accompany an evidence handoff. No fresh environment installation, independent student reproduction, current-source confirmatory matrix or general Qwen accuracy is claimed.
- Abrupt crash recovery is not automatic: unfinished journal entries, orphan raw files and retained execution locks fail closed. Preserve them for audit.

Final software verification: **683 tests passed**, Ruff passed and mypy passed for 57 source files. The initial failed logs remain preserved. The final documentation check verifies local links, table values against the receipt, unchanged receipt input hashes, valid SVG XML and `git diff --check`; its output is retained in [documentation-check.log](verification/readme-audit-2026-11-05/documentation-check.log).

Unresolved software-check failures: **none** after the approved rerun. Remaining scientific/provenance limitations and the historical timeout-timing defect are listed above and were not concealed or repaired by changing raw results.
