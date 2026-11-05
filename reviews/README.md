# Approved submission review

The current active approval is [submission/approval.json](submission/approval.json), bound by [submission/freeze-manifest.json](submission/freeze-manifest.json). It records **human_approved=true**, **Amina Mohamednour** and **Mueen Almasri**, review date **2026-11-05**, and the user's explicit statement that the existing datasets, scenarios and reviews were carefully reviewed and approved.

The source of this approval is the user statement. No separately authored reviewer rationale, signature or claim of blinded independence is invented. Exact source/configuration/corpus/documentation and listed dataset hashes identify its scope. [All 62 current scenario approvals](../docs/corpus-review-status.csv) refer to unchanged scientific payloads.

Verify the current bound inputs with `.\.venv\Scripts\python.exe scripts/freeze_submission.py --verify`. The CLI uses this validator and shows the reviewers/status. Source, configuration, corpus, documentation or listed-data drift makes the status explicit rather than carrying approval forward.

Superseded reviews and freezes were moved out of the active tree and preserved in [the historical evidence archive](../evidence/submission-history.zip). Their original false/draft flags describe their original collection state; the active submission approval supersedes their review status without rewriting history. Future blank review templates also remain false until a future explicit approval.

Review approval and execution snapshots are distinct. Current confirmatory execution requires the machine contract snapshot. New evaluations run under the reviewed protocol but their future findings are not retroactively represented as human-reviewed by the prior statement.
