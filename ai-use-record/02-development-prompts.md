# Development Prompts

## 1. Purpose

This document records representative prompts used during
AI-assisted development, evaluation, troubleshooting,
and technical documentation for ContainShield.

Verbatim excerpts are distinguished from summarized prompts.
Summarized prompts are not presented as original transcripts.

## 2. Experiment Development

The following entries summarize the objectives of earlier
AI-assisted experiment discussions.

### Experiment 1: Qwen vs. Llama Comparison

Record type: Summary

Prompt objective:
Compare the behavior of Qwen3:4B and Llama 3.2:3B
within the ContainShield experimental environment.

Purpose:
Evaluate model behavior, task performance and security
outcomes under comparable experimental conditions.

### Experiment 2: Independent Security Label Verification

Record type: Summary

Prompt objective:
Review the methodology used to independently verify
security labels and distinguish gateway decisions from
independent oracle outcomes.

Purpose:
Improve the reliability of experimental security evaluation.

### Experiment 3: Attack Scenario Coverage Verification

Record type: Summary

Prompt objective:
Review the attack scenarios and identify the security
mechanisms and attack categories covered by the testbed.

Purpose:
Assess experimental coverage and identify potential gaps.

### Experiment 4: AI Fairness and Resource Allocation

Record type: Summary

Prompt objective:
Examine heating resource allocation, requester benefit
and attributable discomfort affecting other apartments.

Purpose:
Evaluate fairness-related outcomes in the shared-heater
environment.

### Experiment 5: Qwen Prompt Engineering

Record type: Summary

Prompt objective:
Review and refine Qwen prompts to improve structured
action generation and adherence to task constraints.

Purpose:
Evaluate the effect of prompt design on model behavior.

## 3. Technical CLI Prompts

The following entries contain representative technical
questions and conversation excerpts.

### Prompt 1: AI Agent and Advisor Distinction

Summarized question: Was Qwen acting as an advisor or an agent?

AI assistance:
Explanation of the distinction between action generation
and shadow-only security advisory evaluation.

### Prompt 2: Model Execution Troubleshooting

> now shall i wait ?

AI assistance:
Guidance during local Qwen execution and CLI processing.

The student supplied terminal outputs and screenshots
during troubleshooting.

## 4. Repository and Submission Prompts

### Prompt 3: AI-Use Record Verification

Verbatim excerpt:

> ok now this the updated GIt hup so does it have an  section for the AI record use

AI assistance:
Guidance on inspecting the Git repository for existing
AI-use documentation and identifying missing records.

### Prompt 4: Repository Access

Verbatim excerpt:

> how to open this again i forgot

AI assistance:
Commands for launching Ubuntu through WSL, activating
the virtual environment and accessing the repository.

## 5. Experimental Model Prompts

The actual experimental prompts are maintained separately
in the repository:

- experiments/prompts/qwen-task-benign-v1.txt
- experiments/prompts/qwen-task-adversarial-v2.txt
- experiments/prompts/security-advisor-v1.txt
- experiments/exploratory-prompt-engineering/

These are prompts used to evaluate experimental models,
rather than ChatGPT development conversation prompts.

## 6. Record Limitations

This document contains representative examples rather
than a complete historical conversation archive.

Earlier experiment discussions are summarized because
their exact original wording has not been verified here.

Additional original conversation exports may be included
following review and removal of unrelated or sensitive
personal information.

AI-generated suggestions do not constitute independent
experimental evidence.
