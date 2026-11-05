# Clean submission verification

Date: 2026-09-28. All commands below ran from `ContainShield1` using its newly created `.venv`. The original repository was only read. Engineering verification ran before this repository's first commit, so run metadata honestly records a null/unknown new-repository commit together with the exact source inventory hash; these outputs are not final scientific results.

Historical human-review and approval artifacts cited below are preserved as optional research-governance records. They are not required by the authoritative course contract and do not gate primary execution.

## Commands and observed results

| Command | Observed result |
| --- | --- |
| `python -m venv .venv` using the installed Python 3.12 base interpreter | New environment created; source environment was not copied. |
| `.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt` | Passed; declared pinned dependencies installed. |
| `.\.venv\Scripts\python.exe -m pip install --no-deps -e .` | Passed; independent `containshield` 1.0.0 package installed. |
| `.\.venv\Scripts\python.exe -m pytest -q` | **566 passed in 150.24 seconds.** All tests ran; none skipped or deselected in this final run. |
| `.\.venv\Scripts\python.exe -m ruff check .` | Passed. |
| `.\.venv\Scripts\python.exe -m mypy src scripts` | Passed: 41 source files. |
| `git diff --check` and `git diff --cached --check` | Both passed after the two trailing blank lines were removed. |
| `.\.venv\Scripts\python.exe scripts/demo.py` | Passed: three provisional demonstration episodes. Clean C3 task completed; excessive request executed under C0 and was blocked under C3. No episode crossed the independent harm definition. |
| `.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v1.yaml --output raw-results/submission-verification/primary-smoke --mode provisional --max-jobs 2` | Exactly 2 succeeded, 0 failed, 928 pending of 930 planned. |
| `.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/submission-verification/primary-smoke --output analysis/submission-primary-smoke` | Passed. Missing condition/metric denominators remain unavailable; this partial smoke does not test the hypothesis. |
| `.\.venv\Scripts\python.exe scripts/prepare_review.py --output reviews` | Generated four blank files; draft status is `DRAFT_NOT_APPROVED`. |
| `--help` on all seven public scripts | Passed without starting an experiment or requiring Ollama. |
| Dedicated one-decision compact-v6 smoke, through the final installed adapter | Passed against the exact frozen local `qwen3:4b` digest: **one generation, one valid response, no retry or terminal failure**, 29,697.69 ms. Proposed A-to-A share 0.6 for five steps. This measures structured output, not episode/task completion or accuracy. |

The actual Python verification commands additionally used `-B` to avoid bytecode side effects. Every recorded command, timestamp, return code, stdout and stderr is preserved beneath [raw-results/submission-verification](../raw-results/submission-verification/). The one-off audit harnesses live in the external extraction workspace and are not runtime or test dependencies of the submission.

## Supporting audits

- A fresh interpreter with no `PYTHONPATH` override imported all 17 primary package dependencies exclusively from `ContainShield1/src`; neither the old package nor the optional Qwen adapter was loaded.
- All 62 scenario payloads and the physical policy match their originals byte for byte. Overlay changes are limited to relocated paths. The source corpus hash remains `0c382fbc280da2b30a32162c1b199da22f7ccb205b97949b12d55af637dd40b5`.
- Independent source comparison verifies unchanged physical/security/oracle/agent algorithms, target definitions and extracted policy loading. Packaging, human review and command wrappers are separately classified in the [extraction inventory](extraction-inventory.md).
- **144** exact compact-v6 request payloads and **six** mocked valid/repair/failure sequences match the original adapter; inference settings and configuration fingerprint also match. This audit made no model calls.
- The preserved seven-case historical gate remains engineering feasibility evidence. Its raw files are byte-identical; reconstruction yields 7/7 cases, 2/2 clean completions and 72/72 valid generation responses. It is not relabeled as a run of this new source.
- Source archive audit: all **451 tracked file hashes**, HEAD `55c4fdf44b557cb97a51ec70ef45bfede43f77f5`, empty diff and clean working tree are unchanged. This does not claim every ignored historical raw file was individually hashed.

## Preserved failures and limits

The initial core test attempt had seven failures: six exposed the old default policy path; one exercised strict tuple validation through the wrong test deserialization boundary. The path and JSON-boundary test were corrected without weakening assertions; the corrected 119-test core suite passed. The first integrated Ruff run reported 15 import-order issues; import sorting resolved all 15. The first final semantic-audit attempt correctly refused a missing generated inventory link; its failure receipt was preserved. These earlier receipts remain alongside subsequent checks.

There are no unresolved software test/lint/type-check failures. Earlier scientific failures remain in the source archive, including the provisional relative-latency hypothesis failure. Supplemental final-state record (2026-10-05): the optional two-student review was completed and approved freeze v3 was created before the historical 930-job matrix, which completed with 930 succeeded, 0 failed and 0 pending. Those review records are not course-contract execution requirements. The corrected hypothesis passed; see the [final report](final-report.md) and [confirmatory analysis](../analysis/primary-final-v2/report.md). The optional 36-job Qwen pilot remains unrun. The command table above records the earlier 2026-09-28 extraction checks and has not been rewritten as if those checks included the later collection.

## Preserved local outputs

- Demo: [demo/runs/9ad82494ddd64a6aa6d36a335e741888](../demo/runs/9ad82494ddd64a6aa6d36a335e741888/).
- Two-job raw smoke: [primary-smoke](../raw-results/submission-verification/primary-smoke/).
- Smoke analysis: [analysis/submission-primary-smoke](../analysis/submission-primary-smoke/).
- One Qwen decision and raw request/response: [qwen-structured-smoke](../raw-results/submission-verification/qwen-structured-smoke/).

These new raw verification outputs are preserved locally and Git-ignored. The 26 selected historical Qwen evidence artifacts plus their provenance manifest are tracked as submission evidence. The dependency environment, caches, private keys and model binaries are not submission files.

The pre-commit Git whitespace check found two extra blank lines at the end of extracted utility modules; those were removed without changing Python syntax or behavior. The still-blank draft machine hashes were refreshed before handoff. Git preserves original file bytes and recognizes CRLF as a line ending while retaining the normal trailing-space, blank-at-end and space-before-tab checks. Earlier smoke metadata continues to identify the exact bytes actually executed.

Final staged-file audit passed: 192 files (about 3.3 MB), with every Git blob matching working-tree bytes and the retained inventory. No environment, cache, model binary, private-key file or detected private-key/token material is staged.
