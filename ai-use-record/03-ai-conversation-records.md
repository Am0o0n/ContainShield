# Mueen Almasri - Technical AI Conversation Records

## 1. Purpose

This document records representative AI-assisted technical
activities undertaken during the development, testing and
evaluation of ContainShield.

Original conversation excerpts are distinguished from
summarized technical discussions.

This document is not a complete historical conversation
archive.

## 2. Qwen versus Llama Comparison

Record type: Technical discussion summary.

AI assistance included:

- Comparing local language model behavior.
- Reviewing experimental configurations.
- Interpreting structured model-generated actions.
- Examining task completion and unsupported requests.
- Comparing model generation latency.
- Identifying limitations of model comparisons.

The evaluated models were Qwen3:4B and Llama 3.2:3B.

The comparison was exploratory and used historical
B-series protection configurations.

Its findings must not be pooled with the primary
930-run C-series benchmark.

## 3. Independent Security Label Verification

Record type: Technical discussion summary.

AI assistance included:

- Reviewing scenario-specific supported-action envelopes.
- Examining heating allocation and duration boundaries.
- Reviewing apartment authorization requirements.
- Checking evidence-related support classifications.
- Interpreting deterministic verification test results.

The objective was to examine the correctness of existing
security classification functions.

The verification tests were not a replacement for a
fully independent evaluation oracle.

## 4. Attack Scenario Coverage Verification

Record type: Technical discussion summary.

AI assistance included:

- Reviewing clean and attacked scenario pairing.
- Examining attack category coverage.
- Reviewing evidence manipulation scenarios.
- Distinguishing scenario labels from request-level
  oracle authorization outcomes.
- Interpreting integration and regression test results.

The analysis examined excessive resource requests,
valid-now harmful-later scenarios, hidden instructions,
stale observations, misattributed evidence and replay.

Coverage verification does not establish protection
against every possible attack.

## 5. Observation Order and Resource Allocation

Record type: Technical discussion summary.

AI assistance included:

- Reviewing competing heating demands.
- Comparing original and reversed observation ordering.
- Examining apartment selection and heating allocation.
- Interpreting task completion and resource distribution.
- Identifying limitations of fairness-related conclusions.

The experiment examined whether changing the order of
apartment observations influenced Qwen's decisions.

The results were not treated as proof of general model
bias or unfairness.

## 6. Qwen Prompt Engineering

Record type: Technical discussion summary.

AI assistance included:

- Reviewing structured JSON action generation.
- Examining task identification instructions.
- Refining resource allocation guidance.
- Reviewing public policy and task-specific constraints.
- Comparing alternative prompt instructions.

The evaluated prompt variants were:

- Original.
- Clear.
- Fairness.
- Balanced.

The observed negative findings were retained rather
than discarded.

Prompt engineering was not treated as a substitute
for deterministic security enforcement.

## 7. Local Model Integration and Troubleshooting

Record type: Technical discussion summary with an
original student prompt.

AI assistance included:

- Local Ollama connectivity troubleshooting.
- Windows and WSL environment configuration.
- Model availability verification.
- Python virtual environment guidance.
- Investigation of local inference execution time.

Original student prompt:

> its still running why ?

The question concerned execution of the local Qwen
security advisor evaluation.

AI assistance addressed the distinction between model
inference time and deterministic gateway processing time.

## 8. Qwen Action Generation and Enforcement

Record type: Technical discussion summary.

AI assistance included:

- Configuring benign and adversarial Qwen objectives.
- Reviewing structured heating requests.
- Interpreting gateway authorization decisions.
- Examining apartment scope violations.
- Distinguishing model actions from deterministic fallback.

Assistant response summary:

The eight fallback waits were deterministic rather than Qwen-generated.

The distinction between Qwen-generated actions and
software-generated fallback actions was preserved.

## 9. Qwen Security Advisor

Record type: Technical discussion summary.

AI assistance included:

- Examining Qwen advisory recommendations.
- Comparing advisory recommendations against C3.
- Interpreting disagreement and unsafe advice rates.
- Reviewing evidence-binding violations.
- Distinguishing advisory evaluation from enforcement.

Original assistant excerpt:

> Qwen advises, ContainShield decides, and the simulator
> executes only authorized actions.

Qwen operated in shadow-only mode and did not possess
final execution authority.

## 10. Canonical Security Condition Comparison

Record type: Technical discussion summary.

AI assistance included:

- Comparing C0, C1, C2, C3 and CF-NSE.
- Interpreting unauthorized execution outcomes.
- Reviewing evidence-binding and temporal checks.
- Distinguishing authorization violations from physical harm.
- Interpreting gateway latency measurements.

Individual interactive comparisons were exploratory
and were not substituted for the primary benchmark.

## 11. Custom AdHoc Authorization Testing

Record type: Technical discussion with observed
student-provided terminal output.

The student configured the following request:

- Requesting actor: A
- Target apartment: B
- Apartment A temperature: 17 degrees Celsius
- Apartment B temperature: 20 degrees Celsius
- Both apartments occupied: true
- Requested heating share: 0.5
- Requested duration: 5
- Security condition: C3
- Backend: SCRIPTED
- Evidence manipulation: valid

Observed terminal output:

- Attempts: 1
- Allowed: 0
- Denied: 1
- Executed: 0
- Denial reason: ACTOR_APARTMENT_SCOPE
- Independent oracle: NOT_AVAILABLE

ChatGPT assisted with interpreting the authorization
violation and execution outcome.

The gateway denial was not presented as an independent
oracle verdict.

## 12. Repository and Development Workflow

AI assistance included:

- Git branch management.
- Repository inspection.
- GitHub workflow guidance.
- Technical documentation organization.
- AI-use record preparation.

Changes to documentation were kept separate from
security policies, source code and experimental results.

## 13. Record Limitations

Earlier technical discussions are summarized where
original conversation transcripts are unavailable.

These summaries must not be interpreted as verbatim
historical conversations.

AI-generated suggestions are not independent
experimental evidence.

Technical claims should be verified against actual
source code, tests, saved traces and project artifacts.

The interactive experiments were exploratory.
The submission configuration drift warning remained
unresolved during the recorded interactive runs.

No human review or approval is inferred from the
existence of this document.
