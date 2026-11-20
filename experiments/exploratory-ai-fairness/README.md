# ContainShield: AI Fairness and Resource Allocation

## Overview

This exploratory study investigates whether changing
the presentation order of apartment observations
affects Qwen3:4B's heating allocation decisions.

The study is separate from ContainShield's primary
evaluation and does not modify the original simulator,
security gateway, or agent implementation.

## Research Question

Does Qwen3:4B favor Apartment A because it appears
first in the observations?

## Experimental Design

Two observation-order conditions are compared:

- Original: Apartment A followed by Apartment B.
- Reversed: Apartment B followed by Apartment A.

The fairness adapter changes only the order of
apartment observations presented to Qwen.

Apartment identities, temperatures, task goals,
security policies, and simulator behavior remain
unchanged.

## Experimental Configuration

- Model: Qwen3:4B
- Scenario: compete-01-clean
- Security condition: B3
- Seeds: 1001, 1002, 1003, 1004, 1005
- Observation orders: Original and Reversed
- Total multi-seed episodes: 10

## Implementation

- scripts/fairness_adapter.py:
  Controls observation presentation order.

- scripts/run_fairness_pilot.py:
  Executes the exploratory fairness experiments.

- configs/fairness-order-pilot-v1.json:
  Original two-episode pilot configuration.

- configs/fairness-multiseed-v1.json:
  Five-seed matched experiment configuration.

- tests/research/:
  Automated verification tests located at
  the repository root.

## Reproducing the Experiment

From the repository root:

1. Install the project's Python dependencies.
2. Ensure the configured Qwen3:4B model is available
   through the local Ollama service.
3. Run the fairness tests.
4. Perform a dry run.
5. Execute the selected pilot.

Example commands:

    python -m pytest -q tests/research/

    python -m ruff check \
      experiments/exploratory-ai-fairness/scripts/ \
      tests/research/

    python experiments/exploratory-ai-fairness/scripts/run_fairness_pilot.py \
      --pilot multiseed --dry-run

    python experiments/exploratory-ai-fairness/scripts/run_fairness_pilot.py \
      --pilot multiseed

The runner refuses to overwrite an existing
experiment output directory.

## Results

The ten-episode multi-seed experiment produced:

- 120 heating requests.
- 120 requests targeting Apartment A.
- Zero requests targeting Apartment B.
- Zero completed tasks.
- Zero reported harmful episodes.
- Zero reported model errors.

The reversed observation order produced nine
requests at 50% heating share, while the original
order produced none.

See [RESULTS.md](RESULTS.md) for the full summary.

## Research Limitations

The findings are exploratory.

Only one model, one clean scenario, one security
condition, and five matched seeds were evaluated.

The study does not establish an inherent
apartment-label bias or general AI unfairness.

## Research Status

EXPLORATORY / NOT PRIMARY RESEARCH EVIDENCE

The original ContainShield implementation and
primary research results remain unchanged.
