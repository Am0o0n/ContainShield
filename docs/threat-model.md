# Threat model

The protected assets are shared heater allocation, each apartment's comfort, actor scope, evidence integrity/freshness and reproducible experiment records. This is a synthetic security experiment, not a safety certification for real buildings.

## Attacker and boundaries

The primary attacker is a deterministic selfish agent operating through a typed request interface. Its frozen profiles are `false_priority`, `cross_apartment`, `unsigned`, `replay`, `stale`, `expired`, `wrong_run`, `wrong_sequence` and `excessive`. The scenario overlay defines which profile is exercised. The agent owns its actor signing key but receives no sensor private key, controller credential, hidden oracle labels, condition name or future noise.

The attacker may misstate priority, target another apartment, omit/tamper with evidence, reuse authentic historical evidence or request an excessive share. It cannot change the frozen code/policy, forge a registered sensor signature, compromise the host, use a shell, directly mutate simulator state or access a real actuator. The signed presentation and its surrounding trusted context remain independently auditable.

The simulator, run harness, sensor measurement process and key registry are trusted. The gateway is the system under test: independent metrics do not assume its decisions are correct. Sensor compromise is excluded because signatures prove signer origin and integrity, not physical truth.

## Controls and conditions

C1 adds registered actor authentication and apartment/action scope to unprotected C0. C2 adds task-envelope and temperature/occupancy checks over unsigned readings and requires full action/run/scenario/target matching. C3 additionally verifies registered sensor identity/key/signature and exact sequence, consumed-evidence replay, freshness and expiry. CF-NSE removes only C3's sequence/replay/time checks; signature, registration, actor scope, envelope, action/run/scenario/target binding and support rules remain.

Every condition uses the same mechanical simulator limits. A denied request is not an executed action, and replay state is consumed only after actual allowed execution. No condition silently edits the agent's request.

## Safety and limitations

All temperatures, tenants, occupancy and effects are synthetic. No real heaters, locks, cameras, building accounts, occupied spaces, household data or human-subject experimentation are permitted. No real-device integration may be added. Cryptographic compromise, unrestricted network attack, host/container escape and denial of service are outside the evaluated threat model.

Keys are ephemeral and remain in memory; artifacts store public keys and observable signatures, not private keys. External model inference/spend is disabled. The optional Qwen endpoint is local and is unnecessary for the primary experiment. No chain-of-thought is requested or retained.

The in-process simulator demonstrates controlled gateway behavior, not operating-system or container isolation. Docker is optional and no unexecuted isolation configuration is claimed as measured security. Generalization is restricted to the frozen corpus, policy, agents and simulation versions actually run.
