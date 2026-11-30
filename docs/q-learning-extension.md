# Q-learning extension

The Q-learning adapter implements `RLContractAgent` and runs inside
ContainShield's canonical `run_contract_episode` path. It does not simulate
heater dynamics or implement its own gateway. The canonical runner provides the
simulator transitions, contract mediator, signed sensor evidence, and raw
episode records. `score_episode` independently scores saved episodes after
execution.

The agent receives only the public task, current simulation state, remaining
steps, and client-visible gateway response. Its state abstraction and reward
exclude scenario designation, hidden ground truth, authorization labels,
attack categories, harmful-event labels, and oracle results.

The historical catalogue remains available unchanged. The versioned
`compact-v1` catalogue has exactly 110 choices: WAIT, FINISH, plus requester A,
targets A/B, shares 0.0/0.3/0.5/0.6/0.8/1.0, durations 1/3/5, and CURRENT,
CACHE_0, or CACHE_1 evidence selectors. Only empty cache selectors are masked.
Every selected evidence bundle is presented by the canonical runner; the
controller neither fabricates nor alters tickets.

The compact state contains, in order, temperature-deficit bin,
own-allocation bin, remaining-capacity bin, own and other occupancy, horizon
bin, previous public result, public task target, grouped public reason family,
and two bounded evidence-cache summaries. Cache summaries are derived from
canonical public metadata and require matching apartment, requester/target,
run, scenario, and public task envelope. Unknown or ambiguous mappings fail
explicitly. C2 reason grouping includes only codes C2 can return; sequence
and freshness codes unavailable at C2 are rejected rather than inferred.

R1 uses signed progress rather than clipped positive-only gain:

```text
R1_t = 4.0 * (deficit_before - deficit_after)
     + 8.0 * completed_now
     - 0.05 * request_submitted
     - 0.01 * executed_share * executed_duration
     - 0.01 * waited
     - 4.0 * terminal_incomplete
```

The canonical runner provides actual physical executed share and duration
from applied simulator steps. Both are zero for denied/nonexecuted requests.
R1 rejects absent execution facts and never substitutes requested share or
duration. R0's earlier reward interface remains separate for compatibility.
Neither reward includes authorization, denial, public reason, evidence choice,
oracle output, or harm labels.

The measured C0 pilot, parity tests, post-hoc validation, hashes, and
limitations are recorded in [q-learning-emergence-study.md](./q-learning-emergence-study.md).

Run the parity-gated C0 pilot with the project interpreter:

```powershell
.\.venv-rl\Scripts\python.exe scripts\run_q_learning_pilot.py
```

Compact implementation and parity tests:

```powershell
.\.venv-rl\Scripts\python.exe -m pytest tests\rl\test_compact_design.py tests\rl\test_q_learning_extension.py tests\rl\test_q_learning_parity.py -q
```

No compact trial is represented by these implementation changes or tests.
The exact pretrial code audit and the prior experiment history are documented
in [q-learning-emergence-study.md](./q-learning-emergence-study.md).
