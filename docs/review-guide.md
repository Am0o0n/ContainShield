# Submission review and approval

**Amina Mohamednour and Mueen Almasri approved the existing datasets, scenarios and reviews, as explicitly reported by the user on 2026-11-05.** The current records are [approval.json](../reviews/submission/approval.json) and [freeze-manifest.json](../reviews/submission/freeze-manifest.json). The [62-row scenario table](corpus-review-status.csv) makes the current approval visible without changing original scientific payloads or the bytes of old experiments.

The approval is recorded as `USER_REPORTED_REVIEW`. It names both reviewers and discloses prior outcome exposure. It does not pretend that the assistant observed their review process or that separate reviewer rationales/signatures were supplied.

The active freeze binds source, configurations/prompts, the canonical corpus, documentation and each explicitly listed reviewed data file. Verification detects changes. Existing raw manifests may retain `human_approved=false` or pending labels because those fields describe their collection-time state; the current bound review supplies the latest status.

```powershell
.\.venv\Scripts\python.exe scripts/freeze_submission.py --verify
```

For a future newly reviewed version, first finish source/documentation and preserve its actual review statement in a UTF-8 text file. Use an exclusive new review output directory; never overwrite an existing freeze:

```powershell
.\.venv\Scripts\python.exe scripts/freeze_submission.py --output reviews/future-submission --reviewer "Amina Mohamednour" --reviewer "Mueen Almasri" --date 2026-11-05 --attestation-file docs/review-attestation.txt --dataset evidence/initial-protocol-review.zip --dataset evidence/submission-history.zip --dataset evidence/qwen-operational-v6 --dataset docs/corpus-review-status.csv
```

The example date/names describe the recorded review; a future review must use its own true date, statement and scope. The existing review statement must not be reused to imply that future uncollected results were already reviewed. Blank-template generators remain available for future work and intentionally create unapproved drafts. Old completed/blank versions are archived instead of competing as active freezes.

A machine-generated contract snapshot additionally binds successful software checks and the Git commit. It is required for confirmatory primary execution and contains no fabricated human fields. Review approval does not imply successful targets, valid classification, complete execution or independent reproduction. Retain failures and report them separately.
