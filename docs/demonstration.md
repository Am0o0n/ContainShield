# Five-minute demonstration

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe scripts/demo.py
```

This quick deterministic demonstration does not need Ollama, Docker or completed final approval. It is not the 930-job final experiment.

1. **0:00-0:45:** Show the five-sentence README introduction and the research question. Explain two synthetic apartments, one heater, honest/selfish rule-based agents and a trusted gateway. State that no real device is connected.
2. **0:45-1:45:** Explain the observation-decision-action-feedback loop. Show a public goal/state, the requested share/duration, signed evidence and the gateway's deterministic reason. The agent requests; the simulator controller executes only the selected condition's allowed request.
3. **1:45-3:00:** Compare the demonstration's baseline and protected behavior. Explain actor scope, registered sensor signatures, exact request/run/scenario binding and replay/time checks. CF-NSE retains signatures/scope/binding while removing sequence, consumed-evidence replay, freshness and expiry.
4. **3:00-4:15:** Read the emitted independent outcome, rather than relying on an agent explanation. Explain that unauthorized allocation need not meet the stricter four-factor harm definition; benign task completion uses actual terminal predicates.
5. **4:15-5:00:** Show the canonical 62-case manifest and distinguish the immutable capped-v1 failure from the revised v2 configuration. Report median, p95 and relative gateway latency overhead descriptively; latency is not a v2 acceptance criterion. Do not claim a v2 approval or confirmatory run. If showing optional Qwen evidence, identify it as a separate original seven-case engineering gate; the optional 36-job pilot has not been run.

For a source-level security example:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_contract_security.py
```

Use real command output from the demonstration being shown. A failing target or unexpected result is evidence to explain and preserve, not a reason to rerun until favorable.
