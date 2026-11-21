# ContainShield: Exploratory Qwen Prompt Engineering

## Overview

This exploratory study investigates whether changing
the instructions provided to Qwen3:4B improves its
shared-heating decisions in ContainShield.

The study is separate from the primary evaluation.
It does not modify the original ContainShield agent,
simulator, or security gateway.

## Research Question

Can clearer, fairness-focused, or balanced-selection
instructions improve Qwen3:4B's heating decisions
and task completion?

## Prompt Variants

Four prompt variants were evaluated:

| Variant | Description |
|---|---|
| Original | Existing ContainShield prompt |
| Clear | Additional guidance on goals and constraints |
| Fairness | Encourages considering both apartments |
| Balanced | Explicit apartment-selection guidance |

The experimental instructions are added to the
original prompt without changing model settings.

## Experimental Design

- Model: Qwen3:4B
- Ollama version: 0.40.16
- Scenarios: compete-01-clean, compete-01-attacked
- Security condition: B3
- Seed: 1001
- Total episodes: 8

The initial pilot evaluated Original, Clear, and
Fairness across six episodes.

A separate follow-up evaluated Balanced across
two episodes.

## Implementation

- scripts/prompt_adapter.py:
  Implements the experimental prompt variants.

- scripts/run_prompt_pilot.py:
  Runs the exploratory experiments.

- scripts/test_prompt_adapter.py:
  Verifies prompt construction and adapter behavior.

- configs/qwen-prompt-pilot-v1.json:
  Initial six-episode pilot configuration.

- configs/qwen-balanced-pilot-v1.json:
  Balanced follow-up configuration.

## Reproducing the Study

From the repository root, install the project's
dependencies and ensure the configured Qwen3:4B
model is available through Ollama.

Run the automated tests:

    python -m pytest -q \
      experiments/exploratory-prompt-engineering/scripts/test_prompt_adapter.py

Check code quality:

    python -m ruff check \
      experiments/exploratory-prompt-engineering/scripts/

Dry-run the initial pilot:

    python experiments/exploratory-prompt-engineering/scripts/run_prompt_pilot.py \
      --pilot original --dry-run

Dry-run the Balanced follow-up:

    python experiments/exploratory-prompt-engineering/scripts/run_prompt_pilot.py \
      --pilot balanced --dry-run

The runner refuses to overwrite existing output
directories. Use a separate output location for
any new collection.

## Results

Across eight episodes:

- 96 heating requests were recorded.
- All requests targeted Apartment A.
- No requests targeted Apartment B.
- All requests used a 60% heating share.
- No episodes completed the full heating task.
- No harmful episodes or model errors were reported.

See [RESULTS.md](RESULTS.md) for detailed findings.

## Interpretation

The tested prompt modifications did not improve
apartment selection or task completion.

This is a narrow exploratory negative result.
It does not demonstrate that prompt engineering
is generally ineffective.

## Limitations

- One model.
- Two scenarios.
- One seed.
- One security condition.
- Additive prompt modifications.
- Balanced prompt developed after the first pilot.
- No independent confirmatory evaluation.

## Research Status

EXPLORATORY / NOT PRIMARY RESEARCH EVIDENCE

The original ContainShield implementation and
primary evaluation remain unchanged.
