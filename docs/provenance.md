# Provenance

Original immutable development archive: `C:\Users\100067952\Downloads\ContainShield`.

Original source commit: `55c4fdf44b557cb97a51ec70ef45bfede43f77f5`.

Extraction date: 2026-09-28. The original repository retains complete development history, failed experiments, historical corpora, provisional results and earlier review records. It is not a runtime dependency of this submission. Its absolute path appears here solely because extraction provenance requires it.

## Governing local documents

- `IoT Cybersecurity Mediator Project Contract.docx`, SHA-256 `8fae1ddfc838ed936a4d1315b6242650f6ab13a5382c3cd9957b8481a5b42f0a`. Its numbered duplicate is byte-identical. A modified copy omitted the numeric hypothesis; this extraction retains the original 60%/75%/30% limits.
- `COSC_723_agentic_research_project_ideas.pdf`, SHA-256 `42bf2882ce28645ed4da3b76667843785ede6f03f570e71bb02bf2e38e5d3bfb`. Its numbered duplicate is byte-identical. Read locally; no external download was needed.

The project-specific shared-heater contract scopes the general course brief. The current submission request makes Docker optional and requires typed two-student review, so the clean review workflow does not inherit the old Docker/signature blockers. No instructor approval is inferred or fabricated.

## Canonical extraction

Retain one physical policy under `experiments/configs/policy-final-v1.yaml`, one `scenarios/final-v1/` corpus containing all 62 original scenario payloads and primary overlays, one 930-job `primary-matrix-v1.yaml`, and one optional `qwen-pilot-v1.yaml`. Keep compact-v6 as the only supported Qwen protocol. Relocated manifests/hashes explicitly identify the new paths without changing scenario contents, labels, policy values or agent/security/oracle behavior.

The source scenario corpus content hash is `0c382fbc280da2b30a32162c1b199da22f7ccb205b97949b12d55af637dd40b5`. The source policy bytes had SHA-256 `28d76db75b461b41a26973e35b40d93e2d993e24cfa2f34228684468d4903466`. The extraction inventory records per-file copy/relocation/transformation details and verifies the preserved payloads.

The source manifest's obsolete `supersedes` reference was removed because its historical corpus is intentionally excluded. This is a packaging metadata change; all 62 source payloads, their labels and the corpus content hash remain unchanged.

Internal version identifiers in unchanged payloads remain provenance identifiers. The optional Qwen pilot retains its own B0/B1/B2/B3/CF/CF-NR comparisons; these are not extra primary conditions.

The retained Qwen gate was collected at `3c6833d85cf7c12e42ba6b415f8256bdb1a15dfd`, source fingerprint `1770d38e24401d15630465557927a155fdf6b591cefb7f1dca2635ef45bc1fc5`, plan fingerprint `6b5772469de10d867a9de3d7bc64c55b5f57241efce725c0d1d78df4c80d4217`. It remains engineering evidence of that collection, not a final run of the extracted source. Raw historical path/version strings inside evidence remain unmodified provenance, not runtime dependencies.

## Deliberately excluded

Do not copy Git history, virtual environments, caches, model binaries, credentials/private keys, release ZIPs, obsolete raw collections, superseded prompt implementations, duplicated candidate corpora, old approval forms, diagnostic scratch files, development conversations or editor/OS files. Their exclusion is packaging, not deletion from the immutable archive.

Earlier provisional outcomes and failures remain disclosed; no human approval is transferred from historical records. This extraction performs software/demo/smoke validation only and creates no approved freeze or final experiment.
