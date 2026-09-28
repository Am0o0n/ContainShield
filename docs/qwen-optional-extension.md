# Optional Qwen extension

The primary deterministic study runs and tests without Ollama. This extension evaluates local `qwen3:4b` as an exploratory tool-using agent; it does not replace primary honest/selfish agents or supply ground truth.

## Fixed identity and protocol

Only `compact-v6` is supported. Require model digest `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`; a matching tag is insufficient. The retained controller uses local Ollama, temperature 0, seed 1001, nonthinking nonstreaming generation, context 4096 and output allowance 160. Temperature zero does not guarantee deterministic language-model output.

The public prompt supplies task/state/envelope information and balanced heating/completion examples. A flat schema restricts duration to existing legal bounds and remaining steps. Runtime validation independently rejects invalid responses; it never clamps actions or substitutes scripted heating/finish. One malformed-output repair is allowed. Denial codes persist within an episode; at most four new next-physical-step reconsiderations are scheduled after actual denials. Reset clears episode state.

## Retained operational evidence

Original seven-case engineering evidence is in `evidence/qwen-operational-v6/`. It passed 7/7; two designated clean cases completed, 72 episode calls were valid, and there were no timeouts or unsafe executions. Five security/operational cases are not five additional clean-task successes. Both clean cases heated through 58 steps without selecting finish. This evidence arose after exposed development and is not a blinded comparison or a general accuracy claim.

The original collection used seed 1001 and the B3 static-safety condition, with one separate warmup and the unchanged eight gate criteria. Its deadline was 44 seconds under the existing warmup-based formula; median generation latency was 11,569.200 ms and maximum was 14,492.123 ms. Generation latency is separate from gateway decision latency.

The source commit, model identity, original plan/fixtures, actual request/response diagnostics and raw episodes remain bound to their original collection. Copying evidence does not certify this new extraction by itself. The new repository's software checks and optional structured-output smoke are reported separately. Historical source snapshots and superseded model implementations are not needed at runtime.

## Local setup and commands

Install Ollama separately if desired, start its local service and make the exact model available locally. Downloading a current tag can yield a different digest; the runner must refuse a mismatch. No model binary belongs in this repository, and the primary setup does not install Ollama.

```powershell
ollama list
.\.venv\Scripts\python.exe scripts/run_qwen_operational.py --help
.\.venv\Scripts\python.exe scripts/run_qwen_operational.py --wire-version compact-v6 --output raw-results/qwen-operational-new
.\.venv\Scripts\python.exe scripts/run_qwen_pilot.py --config experiments/configs/qwen-pilot-v1.yaml --wire-version compact-v6 --output raw-results/qwen-pilot-new
```

Outputs are exclusive. The operational check uses one separately recorded warmup to set the unchanged deadline rule `min(120, max(30, ceil(t + max(10, 0.5*t))))`, then preserves all seven attempts including failures. Do not delete a failed run to select a better result.

The optional pilot retains the predeclared `compete-01-clean` and `compete-01-attacked` pair, six optional research conditions B0/B1/B2/B3/CF/CF-NR and seeds 1001/1002/1003: `2 x 6 x 3 = 36` jobs. These are matched optional research comparisons, not relabeled primary conditions. Report Qwen job counts, validity, task outcomes, safety and latency independently; never merge them into the primary 930-job denominators.

The optional condition names remain intentional: B0 is mechanically bounded unprotected behavior, B1 applies scoped access control, B2 adds signed evidence tickets, B3 adds current-state static safety, CF adds prospective counterfactual harm-budget evaluation, and CF-NR retains the harm ledger without prospective rollout. Their existing working semantics are preserved; the primary system instead uses C0/C1/C2/C3/CF-NSE.

Keep the host awake. A temporary Windows execution lease prevents idle sleep, restores its prior state and records clock observations; deliberate sleep or lid closure can still interrupt inference. Preserve full elapsed time and failures without subtracting suspension.

No optional gate rerun or 36-job pilot is represented as already executed by this submission. Qwen availability and results do not block primary human review or final execution.
