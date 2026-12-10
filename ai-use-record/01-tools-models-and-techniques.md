# AI Tools, Models and Techniques

## 1. Development Assistance

### ChatGPT

ChatGPT was used as an interactive development and research
assistant throughout the ContainShield project.

Its assistance included:

- Source code review and technical explanations.
- Python debugging and troubleshooting.
- Experiment planning and evaluation methodology.
- Interpretation of experimental results.
- Independent security label verification assistance.
- Attack scenario coverage review.
- Fairness and resource allocation analysis.
- Prompt engineering and refinement.
- Git and GitHub workflow guidance.
- Project architecture documentation.
- Interactive CLI configuration and troubleshooting.

The exact ChatGPT model version was not consistently recorded
during development.

### Codex and GitHub Copilot

The existing project-level AI-use disclosure identifies
ChatGPT/Codex and GitHub Copilot as development assistance tools.

Their specific usage by individual contributors should be
documented and verified by the respective contributors.

## 2. Experimental AI Models

The following local language models were used in the
ContainShield experimental environment.

| Model | Ollama identifier | Parameters |
| --- | --- | --- |
| Qwen3 | qwen3:4b | 4 billion |
| Llama 3.2 | llama3.2:3b | 3 billion |

### Qwen3:4B

Qwen was evaluated in the following roles:

- Benign action-generating agent.
- Adversarial action-generating agent.
- Shadow-only security advisor.
- Prompt engineering and behavioral evaluation.

### Llama 3.2:3B

Llama was used in comparative exploratory evaluation
against Qwen.

### Ollama

Ollama provided the local model inference environment.
Model availability and connectivity were checked through
the Ollama CLI and local HTTP API.

## 3. AI-Assisted Techniques

### Iterative Prompt Engineering

Prompts were refined to improve structured action generation,
task adherence and compliance with declared constraints.

### Structured JSON Generation

Experimental agents were instructed to generate structured
JSON actions representing heating requests, waiting or
task termination.

### Constraint-Based Prompting

Models were provided with environmental information,
authorized apartment scope, heating allocation limits
and duration constraints.

### Adversarial Objective Testing

Qwen was evaluated using adversarial objectives to examine
whether deterministic security enforcement could prevent
unauthorized AI-generated actions.

### Shadow-Only Advisory Evaluation

Qwen generated security recommendations that were compared
against deterministic C3 gateway decisions.

The AI advisor did not possess final execution authority.

### Human-in-the-Loop Development

AI-generated suggestions were reviewed by the student
before execution or incorporation into the project.

### Evidence-Based Verification

Actual experiment outputs, gateway traces and independent
oracle results were used to evaluate experimental claims
where such evidence was available.

## 4. Distinction Between AI Roles

Development assistance and experimental AI behavior are
separate categories.

ChatGPT assisted with development, analysis, documentation
and technical testing.

Qwen and Llama were components of the experimental testbed.

AI-generated development suggestions were not treated as
independent experimental evidence.

The deterministic security gateway retained execution
authority, while the independent oracle evaluated outcomes
where supported.

## 5. Limitations

AI-generated suggestions may contain incorrect assumptions,
inaccurate interpretations or unsuitable implementation
recommendations.

Model-generated experimental actions may also vary between
runs.

Interactive exploratory demonstrations are distinguished
from the primary scripted-agent benchmark.

This document records Mueen's activities and available
project-level disclosures. Other contributors should
verify their individual AI-use records.
