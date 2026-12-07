# Synthetic case sources

Each JSON file contains an `id`, `prompt_id`, `category`, `input`, and `expected`. The builder requires at least 20 files, at least one case per prompt, and at least four cases in the supported edge categories. A case's input and expected output must validate across all versions of its prompt.

From the student folder, run `python -m tools.build_golden_set` to regenerate `data/golden_set.jsonl`. The checked-in fixtures illustrate the demo policy. For an assessed benchmark, use independently authored and verified cases.
