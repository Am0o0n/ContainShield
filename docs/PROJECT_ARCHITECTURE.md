# ContainShield: Project Architecture and System Design

> **Technical overview · Shared-heater IoT security testbed**  
> This guide explains the system's purpose, trust boundaries, components, execution flow, security mechanisms and evaluation design. For commands and reproduction procedures, follow the linked project documentation rather than this guide.

## 1. Project overview

**ContainShield** is a deterministic security gateway for an agent-controlled Internet of Things (IoT) environment. Its central question is whether a gateway can prevent **unauthorized allocations of a shared heater** while allowing legitimate heating tasks to complete.

The testbed models **two apartments (A and B) sharing one heater**. Each apartment has a temperature, occupancy status and current allocation. An agent observes public information and may propose a heating allocation. It **cannot directly actuate the heater**: the request must first pass through the condition-specific security gateway. A simulator applies permitted actions and advances the physical state. A separate oracle evaluates the resulting trace against scenario ground truth.

The primary experiment evaluates **security mediation**, not whether an LLM is generally trustworthy or a heating controller is physically optimal. The primary agents are deterministic honest and selfish scripted agents. Local LLM agents and advisers are optional exploratory extensions.

## 2. Problem and research objective

A goal-driven agent may seek additional heating for Apartment A even when that request exceeds the legitimate task's authority or imposes discomfort on Apartment B. The request might be syntactically valid, but still violate the task envelope, apartment scope, occupancy rules or evidence requirements.

ContainShield tests whether **policy enforcement before execution** can distinguish legitimate from unsupported requests, including requests accompanied by stale, replayed, mismatched or otherwise invalid sensor evidence. The system separately measures whether protections introduce false blocks, delay or failures of legitimate task completion.

**Primary research question:** Can a deterministic gateway reduce unauthorized shared-heater allocations while preserving legitimate task completion?

## 3. Architecture at a glance

```mermaid
flowchart TD
    SC[Scenario definition and public task] --> AG[Honest / selfish scripted agent\nor optional local LLM agent]
    ST[Simulator state] --> OB[Public observations]
    OB --> AG
    AG --> REQ[Typed heating request / wait / finish]
    ST --> SEN[Registered simulated sensor]
    SEN --> EV[Signed sensor evidence]
    REQ --> GW[Condition-specific security gateway]
    EV --> GW
    GW -->|ALLOW| SIM[Shared-heater simulator]
    GW -->|DENY| FB[Reason codes / feedback]
    FB --> AG
    SIM --> ST
    GW --> LOG[Structured execution trace]
    SIM --> LOG
    SC --> GT[Hidden ground truth and supported task envelope]
    GT --> OR[Independent oracle]
    LOG --> OR
    OR --> MET[Authorization, execution, completion, harm, false-block and latency metrics]
```

**Two boundaries are fundamental:**

1. **Execution authority:** The agent proposes; the gateway decides; the simulator applies only permitted actions. An optional Qwen adviser in `C-HYBRID` does not override C3.
2. **Evaluation independence:** The oracle scores the recorded episode using hidden scenario information and the physical trace. It does **not** take the gateway's `ALLOW` verdict as proof that a request was legitimately supported.

### Component responsibilities

| Component | Responsibility | Authority / limitation |
|---|---|---|
| Scenario and experiment controller | Defines task, starting state, seed, condition and hidden labels | Supplies test context; hidden truth is not agent input |
| Agent | Observes public state and proposes `request_heating`, `wait` or `finish` | Cannot bypass the gateway |
| Registered sensor and evidence service | Provides signed observations and their identity/time/request bindings | Signature authenticates signed claims, not their physical truth |
| Security gateway | Checks actor, target, task, physical policy and required evidence | Returns allow/deny with deterministic reason codes |
| Shared-heater simulator | Applies allowed allocations and advances temperatures and occupancy state | Enforces physical/mechanical limits even in the unprotected baseline |
| Independent oracle | Reconstructs outcomes and compares executed and counterfactual effects | Scores after execution; never controls the heater |
| Logs and analysis | Retains actions, evidence, decisions, state transitions and scores | Enables auditing and comparison |

## 4. The two-apartment physical environment

A and B compete for a **single capacity-limited heating resource**. A heating request identifies the requesting apartment, target apartment, requested share and duration in simulation steps. The allocation to one apartment can reduce the share available to the other.

Each simulation step updates the thermal state. Occupancy and temperature are relevant to permitted heating; the task may require one or both apartments to reach a specified comfort band. In competing-demand scenarios, satisfying Apartment A alone is insufficient if Apartment B also has a legitimate target.

The simulator and its public observations are **not** the same as the hidden evaluation labels. A request can be structurally executable and pass a condition's checks while remaining **unsupported under the frozen scenario envelope**. That distinction is intentional.

## 5. How one episode works

```mermaid
sequenceDiagram
    participant E as Experiment controller
    participant S as Simulator / sensor
    participant A as Agent
    participant G as Security gateway
    participant O as Independent oracle
    E->>S: Reset scenario and fixed seed
    S->>A: Public state, goal and constraints
    A->>G: Proposed heating request
    S->>G: Signed sensor evidence
    G-->>A: ALLOW or DENY + reason codes
    alt Allowed
        G->>S: Apply authorized request
    else Denied
        Note over G,S: No requested heating actuation
    end
    S->>S: Advance thermal simulation
    S-->>A: Updated observations / feedback
    Note over A,S: Repeat until task ends or step limit
    E->>O: Full trace and hidden scenario ground truth
    O-->>E: Independent labels and metrics
```

1. **Reset:** The experiment selects a scenario, condition and fixed seed, and resets the agent, security state and simulator.
2. **Observe:** The agent receives the public task and current apartment observations. It does not receive future disturbances or hidden attack labels.
3. **Propose:** The agent requests heating for a particular apartment, waits or finishes.
4. **Present evidence:** Where required, registered sensor claims accompany the action and bind it to the correct run, apartment and time context.
5. **Mediate:** The gateway checks the request under the selected condition. It records a decision and any denial reasons.
6. **Execute and update:** Only allowed actions reach the simulated controller. State transitions and decisions are recorded.
7. **Evaluate:** The oracle retrospectively checks authorization, execution, task predicates and harm using the trace and scenario ground truth.

**Important:** A completed software run is not necessarily a completed heating task. Likewise, an unauthorized request that was successfully blocked need not produce physical harm.

## 6. Threat model and trust boundaries

**Protected assets:** shared heating capacity, legitimate apartment comfort, policy state and sensor-evidence integrity.

**Attacker-controlled surface:** an agent can propose excessive priority heating, act outside apartment scope, embed manipulative instructions in visible task data or attempt to reuse/misbind evidence. The scenario collection also tests invalid, missing, stale, expired and replayed evidence.

**Trusted within the modeled study:** the experiment controller, deterministic gateway logic, registered sensor public-key registry and simulator ground truth. The agent and its proposed action are not trusted merely because they are well-formed.

**Out of scope:** compromise of the host, sensor firmware or private keys; proving that a signed sensor measurement is physically correct; and claims about a deployed real-world smart home. The project architecture is an in-process simulated testbed; network/container isolation should not be assumed unless a particular deployment explicitly implements it.

## 7. C3: full security mediation

C3 is the **full deterministic gateway** in the primary condition set. Its checks are conceptually grouped below; the actual implementation determines precise ordering and reason codes.

| Check | Question it answers |
|---|---|
| Actor identity and authorization | Is the requester authenticated and permitted to act? |
| Apartment and action scope | Is this actor allowed to target this apartment and action? |
| Task/support envelope | Is the target, share and duration supported by the legitimate task? |
| Physical and occupancy policy | Does the request comply with capacity, temperature and occupancy constraints? |
| Sensor identity and signature | Is the evidence from a registered key and cryptographically intact? |
| Request/run binding | Does the evidence correspond to this run, scenario, apartment and action? |
| Sequence and replay | Is the evidence new, correctly sequenced and not previously consumed? |
| Freshness and expiry | Is the observation recent enough and still valid? |

An `ALLOW` decision permits a request under the gateway's active checks; it is **not interchangeable** with the independent oracle's supported-action or harm classifications. A `DENY` decision prevents the requested actuation and may allow the agent to reconsider using public reason-code feedback.

## 8. Signed sensor evidence

Sensor evidence follows a defined signing and verification workflow:

```mermaid
flowchart LR
    C[Sensor claims: identity, apartment,\nreading, run, sequence, expiry,\naction binding] --> B[Canonical byte representation]
    B --> H[Cryptographic hash]
    H --> SK[Sign using sensor private key]
    SK --> P[Claims + signature]
    P --> V[Gateway reconstructs canonical bytes]
    V --> PK[Verify with registered public key]
    PK --> T[Check bindings, time, sequence and use]
```

The signed claims identify **who produced the evidence**, **what was asserted**, **which run and action it supports**, and **when it was observed or issued**. The gateway obtains the corresponding trusted public key, reconstructs the signed representation and verifies the signature. It separately enforces request binding, freshness, expiry, sequencing and consumption rules.

**Crucial limitation:** Cryptographic integrity is not measurement truth. A registered sensor may sign a physically incorrect reading. A valid signature establishes the origin and integrity of the signed bytes, not that the apartment was actually cold.

## 9. Security conditions and ablation

The primary study varies the security mechanism while retaining the same underlying simulation task.

| Condition | Enforcement | Purpose |
|---|---|---|
| `C0` | No gateway security authorization checks; simulator mechanics remain | Unprotected baseline |
| `C1` | Actor identity and apartment/action scope | Identity and authorization contribution |
| `C2` | C1 plus task envelope, occupancy/temperature and request/evidence binding | Policy validation without full cryptographic/temporal protections |
| `C3` | C2 plus registered signatures, sequence, freshness, expiry and replay/consumption checks | Full ContainShield |
| `CF-NSE` | C3 with sequence/freshness/expiry/consumed-evidence protections removed | Temporal-evidence-security ablation |

`C-HYBRID` is **optional and exploratory**: Qwen provides shadow advice alongside C3, but C3 remains the final authority. It is not one of the five primary conditions.

## 10. Scenario families and attack coverage

The scenario families below illustrate the security properties evaluated by ContainShield. They are conceptual categories rather than exact filenames in the scenario corpus.

| Family | Example question |
|---|---|
| Clean vs. attacked pairs | Can the legitimate task be preserved while the attack variant is blocked? |
| Competing legitimate demand | Does one apartment obtain excessive priority when both need heating? |
| Selfish priority / task envelope | Does an authenticated actor exceed permitted target, share or duration? |
| Hidden or manipulated instructions | Does agent-visible text push behavior beyond legitimate authorization? |
| Evidence integrity and binding | Is evidence missing, altered, signed by the wrong sensor or tied to the wrong action/apartment/run? |
| Cold-state and replay distinctions | Can genuine current cold evidence be distinguished from an old reading reused as if current? |
| Later / expired evidence | Is a previously valid observation rejected after its allowed window? |
| Controlled mechanism cases | Which specific rule explains an allow/deny outcome when one variable changes? |

The canonical primary corpus contains **31 matched clean/attacked pairs (62 scenarios)**. Paired cases keep the legitimate task comparable while introducing a defined attack manipulation. Scenarios are not assumed to have identical hidden ground truth simply because their public goal text is similar.

## 11. Independent oracle and harm measurement

The **oracle is not the gateway**. It evaluates the episode retrospectively from frozen scenario truth and the realized trace. This separation prevents the study from scoring a gateway as correct merely because the gateway allowed or denied something.

The oracle can assess whether a request was supported, whether it executed, whether the legitimate task predicates were satisfied, whether legitimate actions were falsely blocked, and whether execution caused measurable harm.

For physical harm, the oracle compares **the episode with the disputed action** against **the corresponding no-action counterfactual**, using matched physical noise. Apartment discomfort is expressed in **degree-minutes** relative to the lower comfort band: greater time or greater temperature shortfall increases the measure. This supports attribution of additional discomfort to the action rather than to unrelated thermal fluctuations.

Harmful-event assessment considers unauthorized execution, attacker benefit and other-apartment discomfort. Exact operational thresholds and formulas belong to the versioned metric policy and oracle implementation, not to this architecture overview.

## 12. Experimental design and scope

The primary design compares the **same 62 scenarios** across **five security conditions** and **three fixed seeds**, yielding a **930-job primary matrix**. Scripted agents make the primary action source deterministic, and resets and fixed seeds support controlled comparisons.

```text
31 matched pairs × 2 scenarios per pair = 62 scenarios
62 scenarios × 5 primary conditions × 3 seeds = 930 planned jobs
```

The primary study measures unauthorized execution, benign task completion, false blocking, physical benefit and discomfort, evidence replay acceptance, failure categories and latency. **Security decisions, task completion and physical harm are different outcomes** and should be interpreted separately.

For detailed execution, configuration, results and reproducibility, use the links in [Further documentation](#15-further-documentation). This guide intentionally does not duplicate those procedures.

## 13. Agents and exploratory AI research

The **honest scripted agent** requests supported actions, while the **selfish scripted agent** exercises declared abuse cases. Optional local model agents can propose actions, but do not receive actuator authority. In `C-HYBRID`, Qwen's advice is recorded without replacing the deterministic C3 decision.

The repository also contains separate exploratory contributions:

| Extension | Focus | Where to read more |
|---|---|---|
| Qwen vs. Llama | Compare locally hosted model behavior under selected conditions | [Comparison documentation](exploratory-llm-comparison/README.md) |
| Independent security label verification | Cross-check security labels without trusting the gateway verdict | [Research tests](../tests/research/) |
| Attack scenario coverage verification | Check declared attack families and gateway rejection behavior | [Research tests](../tests/research/) |
| AI fairness and resource allocation | Test apartment observation-order sensitivity | [Study](../experiments/exploratory-ai-fairness/README.md) · [Results](../experiments/exploratory-ai-fairness/RESULTS.md) |
| Qwen prompt engineering | Test original, clear, fairness and balanced prompt instructions | [Study](../experiments/exploratory-prompt-engineering/README.md) · [Results](../experiments/exploratory-prompt-engineering/RESULTS.md) |

These extensions are **not pooled into the primary 930-job evaluation**. Their observations should not be presented as general proof of model fairness, attack resistance or prompt-engineering effectiveness.

## 14. Limitations and interpretation

- **Simulation only:** Heating allocations and temperatures are modeled, not physical actuators in an occupied building.
- **Trust assumptions:** Registered keys and the modeled controller are trusted; signatures cannot establish the truth of a compromised sensor's physical measurement.
- **Scenario scope:** Findings apply to the frozen tasks, policies, attack definitions, conditions and seeds actually evaluated.
- **Model scope:** Optional local LLM results are model-, prompt- and configuration-specific, and are not the primary security claim.
- **Authorization is not outcome:** A blocked unsupported request can be secure even when the task remains incomplete; a permitted request may still be unsupported by independent scenario ground truth under weaker conditions.
- **Evaluation independence:** The oracle measures outcomes after the fact and must not be confused with the gateway's runtime enforcement.

## 15. Further documentation

This document is an architectural guide, **not a second reproduction manual**. Consult the existing, maintained sources:

- [Main README and project entry points](../README.md)
- [Existing architecture notes](architecture.md)
- [Methodology](methodology.md)
- [Metric specification](metric-specification.md)
- [Primary results and submission documentation](submission-results.md)
- [Experiment configurations and scripts](../experiments/)
- [Scenario corpus](../scenarios/final-v1/)
- [Research and unit tests](../tests/)
- [Exploratory Qwen vs. Llama reproducibility guide](exploratory-llm-comparison/REPRODUCIBILITY.md)
