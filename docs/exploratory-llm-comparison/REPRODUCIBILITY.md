
# Reproducibility and Evidence Guide

## Study status

This Qwen3:4B versus Llama 3.2:3B comparison is an exploratory extension of ContainShield.

It is separate from the original 930-job primary study and does not claim confirmatory research approval.

## Original source

ContainShield baseline commit:

06f7b54ac8a666efde7098ffcfb3fefe1b57c410

Both model collections used the same planned scenarios, security conditions and simulation seeds.

All 36 matched initial Ollama requests were identical after excluding the model name.

## Model identities

Qwen3:4B:

359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7

Llama 3.2:3B:

a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72

## Experiment implementation

The Llama experiment used a separately adapted local agent and a copied ContainShield simulator runner.

The original agent and runner logic were compared against the baseline, and the intended model integration changes were verified.

Original Llama adapter SHA-256:

8fe445dbf28a9d5389e99b415bd710113c3549b6426be0fe9b442be87904185c

Original comparison runner SHA-256:

237e8517cdd36ef477d7fddd11b6afbe88af791949d9af1ee5291b8ea2701a77

The relocated experiment launcher has been adapted for repository-relative paths. It has not been validated through a new complete collection.

## Experimental evidence

Qwen: 36 raw episodes.

Llama: 36 raw episodes.

The evidence manifest records SHA-256 fingerprints for 194 files across both collections.

The complete raw datasets are not included in this contribution. They must be obtained separately and verified against the manifest.

The machine-readable summary is located at:

experiments/exploratory-llm-comparison/results/summary.json

## Important limitations

- The experiment covers one matched clean/attacked scenario pair.
- The collections are exploratory, not confirmatory.
- Different agent implementations were used.
- Matching initial requests does not guarantee identical later states.
- Generation latency depends on local execution conditions.
- The custom Llama launcher does not provide automatic interruption recovery.
- Zero harmful episodes does not establish general security effectiveness.
- A new execution on a different source revision requires renewed compatibility and reproducibility checks.

## Reproduction requirements

Use the declared model versions, original baseline policy, scenario corpus, and recorded generation settings.

Verify the source and evidence fingerprints before interpreting the results.

Do not overwrite the original raw records or treat reruns as the original collection.
