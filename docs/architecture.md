# Architecture

The primary system has a local observation-decision-action-feedback loop:

```mermaid
flowchart LR
  S[Simulator state] --> O[Public observation and task]
  O --> A[Honest or selfish rule-based agent]
  A --> R[Actor-signed request]
  S --> E[Trusted signed sensor evidence]
  R --> G[Condition-specific gateway]
  E --> G
  G -->|allow| C[Simulator controller]
  G -->|deny and continue| S
  C --> S
  G --> L[Immutable raw records]
  S --> L
  L --> I[Independent reconstruction and oracle]
  I --> T[Scores and tables]
```

The agent sees current public state, goal and permitted action envelope, and retains its decision counter. Its requested share/duration and attack profile remain the original policies. It receives no protection-condition identity, sensor private key, hidden ground truth or future noise.

The gateway evaluates signed actor requests and sensor presentations against registered public keys and trusted run/scenario/sequence/time context. It returns deterministic reasons. Only actual allowed execution consumes evidence; denial does not consume it. Mechanical simulator bounds remain under every condition.

The scorer operates retrospectively on recorded public keys, claims/signatures, complete physical traces and the frozen policy/task. Authorization checks and effect attribution are independent of the gateway verdict. Matched physical branches use the same realized noise only after execution; the agent never receives it in advance.

The optional Qwen adapter implements `compact-v6`, strict structured output, one malformed-response repair, persistent categorical denial history and at most four next-step denial reconsiderations. Its duration schema represents existing public bounds; it neither clamps choices nor silently supplies scripted actions. Its study conditions and denominators are separate from the primary matrix.

The package is self-contained under `src/containshield/`. Main modules retain their tested component roles: `contract_agents.py` supplies primary decisions; `contract_security.py` enforces conditions; `contract_runner.py` executes episodes; `contract_registry.py` handles immutable plans/resume; `contract_metrics.py`, `contract_analysis.py` and `contract_report.py` independently reconstruct and report results. Public scripts are thin entry points.

All controllers and effects are simulation-only. Container/network isolation is an optional deployment choice and is not inferred from this in-process architecture.
