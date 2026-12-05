# Evaluation runs

| Date | Models | Prompts | Golden set | Notes |
|---|---|---|---|---|
| 2026-12-05 | gpt-oss-20b, qwen3.8-27b (Groq) | all; policy_validator 1.0.0 and 1.1.0 | 20 cases | **Baseline run.** Prompt instructions (role, output guidance, few-shots) were still placeholders; business rules R1-R3 and golden set final. Prompts are below the 500/4,000-token rules (838 tokens total). Re-run after the instructions are written. DeepSeek (deepseek-r1-8b, local Ollama) not yet run. |
| 2026-12-05 | gpt-oss-20b, qwen3.8-27b (Groq) | all; policy_validator 1.0.0 and 1.1.0 | 20 cases (NEFT, R4) | **Run with the author's prompt instructions** (8,777 tokens; every prompt over 500). All headline metrics 1.0 for both models; schema valid 1.0 first pass. qwen3.8-27b policy_validator 1.1.0 omits escalation_team on both P1 cases (2 R1 violations). Per-case files are from this run; summary.csv keeps the baseline rows above them (latest row per model/prompt/version is used). DeepSeek (local) still to run. |

