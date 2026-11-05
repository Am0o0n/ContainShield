# Raw experiment evidence

Raw records are immutable: preserve failures, model diagnostics, journals and source/configuration bindings. New collection always uses a new directory. Historical records retain their collection-time approval fields; the current review by **Amina Mohamednour and Mueen Almasri**, user-reported on **2026-11-05**, is bound in `reviews/submission/freeze-manifest.json`.

`primary-submission` is the fresh confirmatory930-job collection. `hidden-hybrid-submission-v1` is the separate full six-case canonical one-seed Qwen/C3 experiment. Older primary, interactive and task-agent examples were moved out of active raw results after their original bytes were preserved in the evidence capsules. Automatically collected new results are not implicitly reviewed by the prior human statement.

Superseded smoke/primary outputs were moved unchanged into `archive/submission-history-2026-11-05/` and preserved in `evidence/submission-history.zip`. There is one active review freeze. A new confirmatory primary run requires the current machine snapshot; review approval does not replace it.

This directory is mostly Git-ignored. The submission packager explicitly includes selected raw evidence and file hashes; a source clone alone is not the experiment bundle. Never fabricate, overwrite or discard results to improve a claim.
