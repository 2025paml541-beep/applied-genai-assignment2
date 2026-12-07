# Evaluation guide

Run commands from the student folder. Install the packages in `requirements.txt`, start Ollama, and check its installed tags against `models/config.yaml`.

## Case and model protocol

1. Build the JSONL from `data/cases/` with `python -m tools.build_golden_set`. The builder checks each input and expected output against every registered version of its prompt. `python -m eval.evaluate --check` verifies rendering and examples without making a model call.
2. Keep the same golden set for model and prompt version comparisons. Each case starts with the specified upstream fields, so a failure in evidence extraction cannot change the input of a readiness test.
3. Use `python -m eval.evaluate --model <tag> --out <directory>` with a configured model. Omit `--model` when all default tags are installed. Use a fresh output directory for each repeated run so its per-model files remain available for consistency checks.
4. Record the exact model tag, digest, quantisation, Ollama version, hardware, context and sampling options. Keep the same hardware and endpoint settings when comparing latency.

## Extended runs

Use the main run for paired prompt and model comparisons. The two additional runs exercise the same readiness cases and both versions with fixed settings to measure consistency.

```text
python -m eval.evaluate --model qwen3:1.7b qwen3:4b deepseek-r1:14b-lmstudio-q4-k-m gpt-oss:20b --out eval/results/extended/runs/main
python -m eval.evaluate --model qwen3:1.7b qwen3:4b --prompt-id rerun_readiness --out eval/results/extended/runs/repeat-1
python -m eval.evaluate --model qwen3:1.7b qwen3:4b --prompt-id rerun_readiness --out eval/results/extended/runs/repeat-2
python -m eval.analyse
```

The DeepSeek configuration uses the `DeepSeek-R1-Distill-Qwen-14B-Q4_K_M.gguf` file from the LM Studio Community GGUF release. To reproduce the local tag, create a Modelfile with one `FROM` line pointing to your copy and run `ollama create deepseek-r1:14b-lmstudio-q4-k-m -f Modelfile`. Ollama uses the template embedded in the file. [DeepSeek GGUF release](https://huggingface.co/lmstudio-community/DeepSeek-R1-Distill-Qwen-14B-GGUF)

Model and prompt-version summaries live with the corresponding run logs. Each model also has a run manifest with its Ollama tag metadata, request settings, timestamps and golden-set SHA-256. The aggregate analysis reads the logs under `eval/results/extended/runs/` and checks that the runs are complete and use the same golden set. Maintain a separate output directory when testing a revised golden set or changing an inference setting.

The extended runs use local Ollama 0.40.21 on a laptop with an Intel Core Ultra 7 255HX, 32 GiB RAM, and an NVIDIA RTX 5060 Laptop GPU. Latency is wall-clock time per request and includes cold model loading when it occurs. Model downloads overlapped with some runs, and the larger models can offload part of the work to the CPU.

## Reading the results

Each run emits a model-named JSONL containing one row per case and prompt version. The JSON and CSV summaries report schema validity, exact-match rate, task metrics, latency, and token usage by prompt version. Compare readiness versions on the paired case IDs.

For evidence extraction, read per-field accuracy alongside source-reference micro-F1. For readiness and approval, inspect decision accuracy and macro-F1 together with reason-code accuracy. For handoff, read the combined status, receiving queue and next-step match, then inspect per-field agreement for the copied IDs.

Treat endpoint errors as incomplete execution. For semantic mistakes, use the per-case expected and actual fields to distinguish a schema violation from a wrong but well-formed decision. Review any unexpected authorizations individually alongside the rules that govern approval.

The [data statement](../data/DATA_STATEMENT.md) explains how the synthetic labels were prepared.

## Prompt length

The four current demo prompts total 4,274 tokens, with each current prompt above 500. The count uses the system text, instructions, examples and output-format text, with special tokens disabled. The tokenizer file at the linked Qwen3-4B revision had SHA-256 `aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4`. Reproduce the counts with `python -m tools.token_count path/to/tokenizer.json`. [Per-version counts](../eval/results/extended/prompt_tokens.csv), [pinned tokenizer](https://huggingface.co/Qwen/Qwen3-4B/blob/1cfa9a7208912126459214e8b04321603b3df60c/tokenizer.json)
