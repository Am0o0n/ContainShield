# Raw experiment evidence

Raw records are immutable: preserve failures, model diagnostics, journals and source/configuration bindings. New collection always uses a new directory. Historical records retain their collection-time approval fields; the current review by **Amina Mohamednour and Mueen Almasri**, user-reported on **2026-11-05**, is bound in `reviews/submission/freeze-manifest.json`.

`primary-final-v2` is the retained historical complete 930-job collection. `qwen-task-extension-v3` and `interactive-extension-v2` retain separately identified exploratory examples. Current submission evaluations use separate directories, recorded in the main README and submission report. Automatically collected new results are not implicitly reviewed by the prior statement.

Superseded smoke/primary outputs were moved unchanged into `archive/submission-history-2026-11-05/` and preserved in `evidence/submission-history.zip`. There is one active review freeze. A new confirmatory primary run requires the current machine snapshot; review approval does not replace it.

This directory is mostly Git-ignored. The submission packager explicitly includes selected raw evidence and file hashes; a source clone alone is not the experiment bundle. Never fabricate, overwrite or discard results to improve a claim.
