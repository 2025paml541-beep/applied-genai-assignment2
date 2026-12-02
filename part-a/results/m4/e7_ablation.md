# E7: prompt ablation and benchmark (M4)

26 questions per row; answering model qwen3:1.7b (local Ollama), judge openai/gpt-oss-120b (Groq) with M3's frozen judge prompt. Input tokens include the whole prompt (instruction + sources); `vs pages` compares with the naive whole-page baseline. Consistency: identical answer + citations (and identical retrieved chunks) over 5 runs of t01, b03, f02.

| Prompt | Correct | Faithful | Faithful + cited | Cited | Refused | Input tok | vs pages | Output tok | P50 s | P95 s | Consistent answers | Consistent retrieval |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline_pages | 20/26 | 20/26 | 20/26 | 26/26 | 0/26 | 2504 | +0% | 54 | 11.24 | 17.64 | - | - |
| m2_default | 19/26 | 19/26 | 19/26 | 26/26 | 0/26 | 1086 | -57% | 38 | 5.13 | 6.78 | 12/15 | 15/15 |
| zero_shot | 19/26 | 16/26 | 16/26 | 25/26 | 0/26 | 1048 | -58% | 115 | 6.74 | 13.03 | 5/15 | 15/15 |
| fstring | 19/26 | 17/26 | 17/26 | 26/26 | 0/26 | 1132 | -55% | 35 | 5.18 | 6.46 | 15/15 | 15/15 |
| three_shot | 18/26 | 22/26 | 22/26 | 26/26 | 0/26 | 1528 | -39% | 24 | 4.56 | 6.1 | 12/15 | 15/15 |
| jinja2 | 20/26 | 17/26 | 17/26 | 21/26 | 0/26 | 1144 | -54% | 30 | 4.94 | 6.28 | 12/15 | 15/15 |
| create | 18/26 | 14/26 | 14/26 | 23/26 | 0/26 | 1220 | -51% | 54 | 5.81 | 9.37 | 10/15 | 15/15 |
| optimized | 19/26 | 17/26 | 17/26 | 22/26 | 1/26 | 1190 | -52% | 32 | 5.09 | 6.54 | 11/15 | 15/15 |

Correct answers by modality:

| Prompt | figure | table | text |
|---|---|---|---|
| baseline_pages | 6/6 | 6/10 | 8/10 |
| m2_default | 6/6 | 6/10 | 7/10 |
| zero_shot | 6/6 | 6/10 | 7/10 |
| fstring | 6/6 | 6/10 | 7/10 |
| three_shot | 5/6 | 6/10 | 7/10 |
| jinja2 | 6/6 | 6/10 | 8/10 |
| create | 6/6 | 7/10 | 5/10 |
| optimized | 6/6 | 4/10 | 9/10 |
