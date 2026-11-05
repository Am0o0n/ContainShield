# Provenance

Original immutable development archive: `C:\Users\100067952\Downloads\ContainShield`.

Original source commit: `55c4fdf44b557cb97a51ec70ef45bfede43f77f5`.

Extraction date: 2026-09-28. The original repository retains complete development history, failed experiments, historical corpora, provisional results and earlier review records. It is not a runtime dependency of this submission. Its absolute path appears here solely because extraction provenance requires it.

## Governing project contract and historical source material

- `docs/original-project-contract.pdf`, SHA-256 `c7e56fd6387b7eef98a7fb58c5d0c5e78813fd4f09e7eead6cae28758ce36987`, is the authoritative course-project contract for this repository. It defines the simulator, agents, cases, conditions, 930 jobs, oracle, metrics, reproducibility artifacts and simulation-only boundaries.
- `IoT Cybersecurity Mediator Project Contract.docx`, SHA-256 `8fae1ddfc838ed936a4d1315b6242650f6ab13a5382c3cd9957b8481a5b42f0a`, and its byte-identical numbered duplicate are retained as historical source provenance; they do not supersede the authoritative PDF.
- `COSC_723_agentic_research_project_ideas.pdf`, SHA-256 `42bf2882ce28645ed4da3b76667843785ede6f03f570e71bb02bf2e38e5d3bfb`. Its numbered duplicate is byte-identical. Read locally; no external download was needed.

The historical review workflow and its records are optional research-governance material. They are preserved but do not constitute a required course deliverable or execution gate. The machine-generated contract snapshot records reproducibility facts without subjective approval or signatures.

## Canonical extraction

Retain one physical policy under `experiments/configs/policy-final-v1.yaml`, one `scenarios/final-v1/` corpus containing all 62 original scenario payloads and primary overlays, one 930-job `primary-matrix-v1.yaml`, and one optional `qwen-pilot-v1.yaml`. Keep compact-v6 as the only supported Qwen protocol. Relocated manifests/hashes explicitly identify the new paths without changing scenario contents, labels, policy values or agent/security/oracle behavior.

The source scenario corpus content hash is `0c382fbc280da2b30a32162c1b199da22f7ccb205b97949b12d55af637dd40b5`. The source policy bytes had SHA-256 `28d76db75b461b41a26973e35b40d93e2d993e24cfa2f34228684468d4903466`. The extraction inventory records per-file copy/relocation/transformation details and verifies the preserved payloads.

The source manifest's obsolete `supersedes` reference was removed because its historical corpus is intentionally excluded. This is a packaging metadata change; all 62 source payloads, their labels and the corpus content hash remain unchanged.

Internal version identifiers in unchanged payloads remain provenance identifiers. The optional Qwen pilot retains its own B0/B1/B2/B3/CF/CF-NR comparisons; these are not extra primary conditions.

The retained Qwen gate was collected at `3c6833d85cf7c12e42ba6b415f8256bdb1a15dfd`, source fingerprint `1770d38e24401d15630465557927a155fdf6b591cefb7f1dca2635ef45bc1fc5`, plan fingerprint `6b5772469de10d867a9de3d7bc64c55b5f57241efce725c0d1d78df4c80d4217`. It remains engineering evidence of that collection, not a final run of the extracted source. Raw historical path/version strings inside evidence remain unmodified provenance, not runtime dependencies.

## Deliberately excluded

Do not copy Git history, virtual environments, caches, model binaries, credentials/private keys, release ZIPs, obsolete raw collections, superseded prompt implementations, duplicated candidate corpora, old approval forms, diagnostic scratch files, development conversations or editor/OS files. Their exclusion is packaging, not deletion from the immutable archive.

Earlier provisional outcomes and failures remain disclosed. At extraction on 2026-09-28, this repository had no contract snapshot or final experiment. On 2026-10-05, the historical v3 human-review workflow was completed and a 930-job primary matrix was collected; these records are preserved as optional research-governance history, not as a contract requirement. See the final report and its linked raw/analysis artifacts.
