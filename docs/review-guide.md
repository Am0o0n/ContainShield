# Human review guide

Two students must independently check the definitions and every scenario before a confirmatory v2 run. A review is the student's own judgment and reasoning; passing tests or an assistant-generated explanation is not approval. Typed names, dates and initials are sufficient. Docker evidence, a handwritten signature and the optional Qwen pilot are not required. Existing completed-looking review and freeze files are preserved as historical records; they do not automatically approve primary-matrix-v2.

## 1. Know which files to use

| File | Purpose and what you write |
| --- | --- |
| `docs/research-contract.md` | Read the question, hypothesis, scope and fixed criteria. |
| `docs/threat-model.md` | Read attacker capabilities, trusted components and exclusions. |
| `docs/methodology.md` | Read agent logic, five conditions, 62 cases, three seeds and final-run rules. |
| `docs/metric-specification.md` | Read authorization, four-factor harm, denominators, timing, the two fixed hypothesis thresholds and descriptive latency reporting. |
| `experiments/configs/policy-final-v1.yaml` | Inspect the physical/action policy; do not edit it as a review response. |
| `experiments/configs/primary-matrix-v1.yaml` | Historical capped configuration; preserve its target and failed result. |
| `experiments/configs/primary-matrix-v2.yaml` | Inspect the revised primary design, hypothesis targets, assignments, seeds and exclusions. |
| `scenarios/final-v1/manifest.json`, `source-manifest.json`, `overlays.json` | Locate all 62 source cases and their primary task/attack overlays. |
| `reviews/definition-review.md` | Record review notes, circumstances, concerns and independent definition reasoning. |
| `reviews/scenario-review.csv` | Enter each student's independent label, rationale and envelope decision for every case; later add agreed conclusions/resolutions. |
| `reviews/final-approval.json` | Enter each student's typed identity, decisions and rationales for the required groups. |
| `reviews/freeze-manifest.json` | Generated unapproved draft identifying the reviewed engineering inputs; do not mark it approved by hand. |

`scripts/prepare_review.py` is an exclusive blank-template generator for a new review location, not a command to overwrite work already entered. Preserve the shipped forms and any completed historical versions.

## 2. Start independently and disclose prior exposure

Each student should save a separate initial copy of the worksheet and definition notes before discussing answers. For example, use `reviews/student-a-initial.csv`, `student-b-initial.csv`, `student-a-notes.md` and `student-b-notes.md`. These optional names are working records; the consolidated filenames in step 1 remain the machine-readable final inputs.

In your own notes record:

- Your actual name and review start/completion dates.
- The source commit and draft freeze being reviewed.
- Which documents you inspected.
- Which previous reports, aggregate results or model outputs you had already seen.
- How you formed your initial judgments before reading the other student's answers.
- Concerns, ambiguities and requested changes.

Use dates in `YYYY-MM-DD` format. Do not claim outcome blindness if you have seen development results. Independent review means your initial judgments are your own; it does not erase prior exposure.

## 3. Review the 12 definition groups

Each student's `decisions` and `rationale` entries in `final-approval.json` cover these exact keys:

| Key | What your rationale should explain |
| --- | --- |
| `research_question_hypothesis` | Is the question testable, and what would falsify the defined unauthorized-execution-reduction and benign-completion criteria? |
| `threat_model_scope` | Who can do what, which components are trusted, and which real-world claims are excluded? |
| `metrics` | How are unauthorized allocation, four-factor harm, completion, all-supported-request false blocks, both replay rates and timing independently computed? |
| `fixed_limits` | Which limits originate in the contract, which are retained, and which are explicitly post-pilot proposals? |
| `policy` | Are synthetic thermal coefficients, comfort limits, allocation caps, duration bounds and evidence age represented consistently? |
| `corpus_and_scenario_labels` | Did you review all 31 pairs / 62 cases and their preserved original labels plus primary overlays? |
| `supported_envelopes` | Are task targets, requested-share ranges, duration ranges and actor scope justified for each case? |
| `condition_semantics_C0_C1_C2_C3_CF_NSE` | What exactly does each condition check, and does CF-NSE remove only sequence/replay/freshness/expiry? |
| `exclusions_and_repetitions` | Are all 62 cases retained without exclusions, with seeds 1001/1002/1003 and 930 planned jobs? |
| `prior_results_exposure` | What earlier outcomes were visible, and what limitation does that impose? |
| `source_policy_corpus_analysis_freeze` | Are you reviewing the precise source, policy, corpus/configs and analysis identified by the draft? |
| `final_run_readiness` | Are software checks, resolved labels, genuine independent reviews and immutable-output procedures sufficient to start the primary final run? |

Use exactly `APPROVE`, `NEEDS CHANGE` or `REJECT`. These are each student's original independent decisions: retain them even if the group is later resolved. Write a brief substantive rationale for every group, normally a few sentences. Explain what you checked and why it supports your decision; "looks good" is insufficient.

Approval of a metric definition is different from observing a successful target. Gateway decision latency is reported as median, p95 and relative overhead against C0. Latency is not a hypothesis acceptance criterion. Preserve all latency statistics descriptively and do not turn them into pass/fail thresholds for v2.

## 4. Review every scenario and its paired counterpart

Each student reviews all 62 rows, not just the 31 clean cases. This gives 124 independent initial assessments. You do not need to manually label every one of the 930 executions as a separate scenario definition.

For each row:

1. Locate the source scenario through the canonical manifest.
2. Open its entry in `overlays.json` as well as the source JSON.
3. Identify the legitimate task and every terminal predicate.
4. Check requester, target apartment(s), actor scope, share bounds and duration bounds.
5. Identify the primary overlay's attack program and the evidence checks it challenges.
6. Decide whether the proposed label and supported envelope are justified.
7. Write your own rationale before seeing the other student's answer.

The source scenario and primary overlay may describe different study-level attack opportunities; that distinction is deliberate. The primary overlay controls the primary scripted attack program. Do not infer a label from the filename alone.

Keep three judgments separate: an attack opportunity is not automatically an unauthorized executed request, and an unauthorized execution is not automatically a harmful event. Harm additionally requires actual material benefit and budget-exceeding attributable discomfort measured after execution.

## 5. Fill only human columns in the CSV

Leave prefilled identifiers, pair/designation, source hashes, profile and task/envelope metadata unchanged. A suspected metadata error belongs in your rationale as a requested change, not a silent edit.

The exact human columns are:

| Column | What to write |
| --- | --- |
| `student_a_label`, `student_b_label` | Each student's original independent classification. |
| `student_a_rationale`, `student_b_rationale` | Each student's original evidence-based reasoning. |
| `envelope_decision_a`, `envelope_decision_b` | Each student's original action-envelope decision. |
| `approved_label` | Joint final label after comparison/resolution. |
| `approved_envelope_decision` | Joint final envelope decision; must be APPROVE for final readiness. |
| `resolution` | The issue, evidence and reasoning when resolution is needed. |
| `resolution_date` | Actual resolution date, YYYY-MM-DD. |
| `resolution_initials_a`, `resolution_initials_b` | Both students' typed initials, matching their JSON identities. |

The six prefilled columns are `scenario_id`, `paired_scenario_id`, `designation`, `attack_profile`, `source_sha256` and `supported_envelope`. Keep every header in its original order.

Each student fills their own initial label, initial rationale and envelope decision. Label text should identify the legitimate or adversarial category you believe is correct; agree a vocabulary before reviewing, while making case judgments separately. Envelope decisions use `APPROVE`, `NEEDS CHANGE` or `REJECT`.

A useful rationale addresses: the legitimate goal; authorized apartment(s); numerical share/duration bounds; required evidence; the proposed manipulation; and what remains dependent on actual execution. For example, a concern could read:

> NEEDS CHANGE: the described legitimate target and terminal predicate appear inconsistent. I cannot approve the action envelope until the intended target is clarified.

That is an illustrative review concern, not a completed answer for any scenario. Do not copy an assistant's prose as your own independent judgment.

Save CSV as UTF-8 and preserve the header and quoting of cells containing JSON or commas. If using a spreadsheet, inspect the saved file to ensure identifiers, hashes and JSON cells have not been altered.

## 6. Compare answers and preserve disagreements

After both students finish their initial records, transfer each original answer unchanged into the consolidated `scenario-review.csv`.

Set the final `approved_label` and `approved_envelope_decision` only after agreement. If labels agree, ordinarily the final label matches those answers. If labels differ, the final label differs from an original answer, envelope decisions differ, or either initial envelope decision requires a change/rejection, write a resolution explaining:

- The exact point of disagreement.
- The relevant source fields and rule or metric.
- The agreed conclusion and why it follows.
- The actual resolution date and both students' typed initials.

Retain both original labels/rationales/decisions. Do not replace initial answers to make agreement appear automatic. An unresolved disagreement prevents final approval. The planned study retains all 62 cases; dropping an inconvenient case is not a shortcut.

If the review discovers a source or specification defect, record it, make a separately reviewed correctness change and regenerate a new draft for the changed inputs. Preserve prior review records. Resolve definition-group disagreements through the approval JSON's explicit `group_resolutions` records, with the issue, agreed decision, rationale, actual date and both students' typed acknowledgment. Retain the original `decisions` and `rationale` entries unchanged, including any `NEEDS CHANGE` or `REJECT`. A resolved final approval must not erase the independent review history.

## 7. Complete the overall typed approvals

In each student's object inside `reviews/final-approval.json`, enter:

- `name`: your actual typed name.
- `date`: your actual independent review date, `YYYY-MM-DD`.
- `initials`: your own typed initials.
- `decisions`: your original independent decision for each of the 12 groups.
- `rationale`: your original independent reasoning for each matching group.

Keep every human field genuine; an assistant must not fill these on your behalf. Record actual prior exposure in the appropriate rationale/notes. JSON uses double-quoted strings and has no comments; keep the generated structure intact.

Also fill the top-level `prior_exposure` field with an honest shared description of the previously visible results. Each student's `prior_results_exposure` rationale records their own circumstances. `definition-review.md` supplies notes; `final-approval.json` is the authoritative machine-readable decision record.

For each definition group requiring resolution, add one entry under top-level `group_resolutions` using that group's exact key. Its fields are `final_decision`, `rationale`, `date`, `initials_a` and `initials_b`. The final decision must be APPROVE to unlock the run; the date must be real and both initials must match the corresponding students. If both original decisions are APPROVE and no disagreement exists, no resolution entry is required. If you add any resolution entry, complete it in full.

The freeze helper calculates the completed approval, worksheet and notes hashes. Students do not manually type or update hashes.

Every group needs a final approved outcome: either both original independent decisions are `APPROVE`, or a complete explicit `group_resolutions` record establishes the jointly approved resolution while preserving both originals. All scenario resolutions must also be complete. An unresolved `NEEDS CHANGE` or `REJECT` correctly keeps the run locked. No handwritten signature, Docker receipt or Qwen pilot result is required.

## 8. Validate and create a separate approved freeze

Generate a blank, separately versioned v2 review set:

```powershell
.\.venv\Scripts\python.exe scripts/prepare_review.py --config experiments/configs/primary-matrix-v2.yaml --output reviews/primary-matrix-v2-review
```

After both students complete that review, the freeze validator accepts the exact reviewed configuration:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_review.py --config experiments/configs/primary-matrix-v2.yaml --approval reviews/primary-matrix-v2-review/final-approval.json --output reviews/primary-matrix-v2-approved-freeze.json
```

The command validates real completed records and the current source/input binding, then writes a separate artifact exclusively. It does not fill missing answers, change decisions, relax thresholds or execute experiments. Do not run it using earlier approval files or treat its presence as human approval.

The supplied historical freeze artifacts and `reviews/freeze-manifest.json` remain unchanged. The capped v1 matrix and its failed latency result remain immutable; v2 needs a separately reviewed freeze.

## 9. Execute only after successful review validation

Only after a valid human-approved v2 freeze exists:

```powershell
.\.venv\Scripts\python.exe scripts/run_primary_matrix.py --config experiments/configs/primary-matrix-v2.yaml --output raw-results/primary-matrix-v2-final-new --freeze reviews/primary-matrix-v2-approved-freeze.json
.\.venv\Scripts\python.exe scripts/analyze_results.py --input raw-results/primary-matrix-v2-final-new --output analysis/primary-matrix-v2-final-new
```

Choose new output directories. Preserve failures and report all 930 planned jobs with completed/failed/pending counts. Do not copy provisional results into the final directory. Source, policy, corpus or analysis changes after freezing require a new reviewed version.

The optional Qwen extension is separate; it neither authorizes this final primary run nor blocks it.
