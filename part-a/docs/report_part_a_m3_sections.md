# Part A report sections — M3 evaluation

**Contributor** Abijith (2025paml617)

## A4 · Golden set and retrieval

The [golden set](../data/golden_set.jsonl) has 46 answerable questions with reference answers, document IDs, 1-indexed pages, and evidence modality. It retains the 35 M1 seed questions and adds 11 questions grounded in the indexed corpus. Nine questions (19.6%) explicitly compare providers. Seven others cover Azure or Google Cloud alone and 30 cover AWS alone. The cross-cloud table cases come from two comparison guides, so those results measure a small set of source documents.

| Split | Text | Table | Figure | Total | Cross-cloud |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dev | 6 | 8 | 6 | 20 | 5 |
| Test | 10 | 10 | 6 | 26 | 4 |

The split keeps each gold document on one side. Use dev for prompt optimisation and reserve test for the final run. M1 and M2 previously used all 35 seeds for E2/E3, including 21 now assigned to test. Five of the 26 test questions are new in M3, so test is a holdout for subsequent prompt work, with partial overlap with earlier retrieval development.

Both retrieval conditions use the committed structured BGE-small index, hybrid cosine/BM25 ranking, automatic routing, the existing two-chunks-per-page cap, and no cross-encoder. The text-only control filters to text before ranking. A hit has the correct document and covers the annotated page, including when a chunk spans several pages. Recall@k is the mean fraction of annotated pages retrieved per question. MRR@10 averages the reciprocal rank of the first gold page, with zero for a miss. Page retrieval alone does not establish answer sufficiency.

| Split | Retrieval | Recall@1 | Recall@3 | Recall@5 | Recall@10 | MRR@10 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Dev | Text only | 0.400 | 0.500 | 0.550 | 0.550 | 0.454 |
| Dev | Multimodal | 0.850 | 1.000 | 1.000 | 1.000 | 0.908 |
| Test | Text only | 0.500 | 0.654 | 0.692 | 0.731 | 0.585 |
| Test | Multimodal | 0.654 | 0.885 | 0.885 | 0.923 | 0.768 |
| All | Text only | 0.457 | 0.587 | 0.630 | 0.652 | 0.528 |
| All | Multimodal | 0.739 | 0.935 | 0.935 | 0.957 | 0.829 |

Test table Recall@5 improved from 3/10 to 8/10 with multimodal retrieval. The figure slice reached 6/6 under both conditions because same-page prose could also count as a match. Multimodal retrieved the gold page for 2/4 test cross-cloud questions at five.

## E5 · Correctness and faithfulness

The evaluator calls M2's shared LLM client with a frozen prompt and validates the judge's JSON response. Correctness compares the candidate with the golden answer, allowing semantically equivalent phrasing. Faithfulness checks the material claims against the exact excerpts behind the citations. A correct uncited answer fails faithfulness. An incomplete answer can pass faithfulness if everything it says is supported. A refusal on these answerable questions fails both. Judge errors are tracked independently and excluded from score denominators.

The judge checks the default chunk-based RAG path and the whole-page baseline. The 12 [calibration cases](../data/judge_calibration.jsonl) are manually labelled examples drawn from the golden references and include uncited, incomplete, wrong and supported answers. A separate [manual audit](../results/m3/manual_audit.jsonl) labels seven selected default-path responses against their golden reference and cited evidence. It is a diagnostic sample. The [benchmark summary](../results/m3/benchmark_summary.json) retains case counts and confusion matrices for both checks.

The judge matched 8/12 calibration labels for correctness and 8/12 for faithfulness. On the manual audit, it matched 5/7 on each axis. It accepted incomplete service lists for Cloud Build and Cloud Router, and sometimes marked uncited or unsupported content faithful. For t01 it credited information present in the cited excerpt that the candidate had omitted. The citation-checked score below also requires at least one resolved citation and a non-refusal. A resolved citation can still be insufficient, so the automatic scores should be interpreted alongside the audit and failure analysis.

| Split | Context | Correct | Faithful | Faithful with citation check | Replies with a resolved citation |
| --- | --- | ---: | ---: | ---: | ---: |
| Test | Chunks | 23/26 | 21/26 | 17/26 | 17/26 |
| Test | Whole pages | 24/26 | 23/26 | 23/26 | 25/26 |
| All | Chunks | 39/46 | 33/46 | 26/46 | 26/46 |
| All | Whole pages | 42/46 | 41/46 | 41/46 | 44/46 |

All 92 baseline answers received a verdict. One judge response returned truncated JSON and was recovered with a higher judge output limit. The whole-page condition scored higher and produced more resolved citations in this run. The chunk condition reduced input tokens and latency, as quantified below. The judge's observed over-scoring limits claims about the size of the quality difference.

## E6 · Latency, consistency and tokens

The benchmark calls the production `answer()` path. The chunk condition uses top five and M2's 1,200-token context budget. The naive condition reconstructs the whole page text of those same hits from the indexed chunks using M2's page baseline. Each question runs chunks first and pages second. The endpoint, index, and tokenizer are warmed before timing. Query latency includes retrieval, prompt construction, answer generation and citation resolution. P50 is the median and P95 is linearly interpolated. Local Qwen token counts use the same accounting for both conditions, and an evidence-gate refusal contributes zero LLM tokens. Judge calls are excluded from the answer timings.

Consistency uses five calls each for a text, table and figure question selected by ID. An identical result has the same answer after whitespace normalization, ordered citations, and refusal status. The LLM response cache is disabled in both conditions. The application answer cache is disabled for one series and starts empty for the other series. A cache hit demonstrates replay behavior. The uncached series tests repeated generation under fixed settings. The Ollama serving layer can still reuse prompt prefixes, so these repeated-call latencies describe a warm service.

| Context | Queries | P50 (s) | P95 (s) | Mean input tokens | Mean output tokens | Mean context tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chunks, default prompt | 46 | 3.97 | 4.27 | 1,073.2 | 294.4 | 816.8 |
| Whole pages, default prompt | 46 | 4.37 | 4.70 | 2,522.2 | 293.9 | 2,297.8 |

Chunk context used **57.4% fewer input tokens** across the 46 pairs. Both warm P95 measurements met the 90-second target. The output lengths stayed similar. With chunks, 41/46 replies used at least 295 locally counted output tokens against a 300-token generation limit, and several exposed analysis text. Fast, repeatable generation alone did not produce usable answers in those cases.

| Question | Uncached identical | Cached identical | Cache hits | Uncached latency range (s) | First cached-series call (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| t01 · Text | 5/5 | 5/5 | 4/5 | 3.459–3.766 | 3.462 |
| b03 · Table | 5/5 | 5/5 | 4/5 | 3.481–3.802 | 3.468 |
| f02 · Figure | 5/5 | 5/5 | 4/5 | 3.450–3.649 | 3.460 |

Each replay rounded to 0.000 s at the pipeline's millisecond resolution.

The M4 prompt set, guardrails, and DoS limiter were absent from the available project branches. The runner accepts the real M4 callbacks via an integration module. Guarded and unguarded calls use the same question, default prompt, and retrieval configuration. The summary reports mean direct guard time and paired end-to-end latency difference. The module must use an isolated limiter identity or reset state between questions if measuring the allowed path. A limit hit is recorded as blocked and counts as a failed answer for these in-scope queries.

## Failure analysis

| Question | Observed failure | Likely cause | Proposed fix and verification |
| --- | --- | --- | --- |
| t03 · Control Tower security OU | The E2 structured BGE-small run missed the gold page. In M3, `aws_050 p.9` ranked eighth and rank one was `aws_056 p.16`. The generation cited a different page. | Similar AWS account governance language appears across multiple documents and pages. The top five contained alternate security-OU guidance. | Inspect the competing sources, expand the accepted evidence if they support all gold facts, and test a title/section-aware reranker on dev. |
| b16 · Cloud Deploy comparison | Gold `gcp_006 p.1` was absent from the top ten. Rank one was `azure_007 p.12`, a different comparison page. | The same cloud services recur across large comparison tables, whose extracted rows compete with adjacent products. | Index individual table rows with headers, then check whether the Cloud Deploy row rises above nearby CI/CD rows. |
| b17 · Cloud Router comparison | Gold `gcp_006 p.2` was absent from the top ten. Rank one was `azure_007 p.15`. | Whole table chunks can match general networking terms and provider names without containing the exact product row. | Boost the exact product name in the product column and retest retrieval and answer completeness for both AWS offerings. |
| t01 · Shield SYN flood mitigation | Gold `aws_080 p.15` ranked third, but the model produced a source-by-source analysis that cut off before a direct answer. | Generation used its output budget on analysis despite the concise-answer instruction. | Verify the installed endpoint's thinking controls and response format, then retry with an instruction-only model or serving template and check both content and completion. |
| f03 · Workflow API authentication | The figure ranked first. The generated analysis selected API Gateway instead of the Cognito user pool and provided no resolved citation. | Linear figure labels include both services but provide weak information about their roles. A generic secure deployment excerpt encouraged an inference from a different architecture. | Preserve diagram relationships or add a caption that names the authentication role, then verify the answer points to the correct component and cites the figure. |

## Reproduction

From `part-a/`, install the project's requirements and configure the M2 LLM endpoint. The measurements use Ollama on one Windows laptop with an RTX 5060 Laptop GPU, `qwen3:4b` for answering, and the separate, larger `llama3.1:8b` judge. Both models use temperature 0 and seed 42. Run the phases in order with a fresh output directory. The same runner can use the project's hosted OpenAI-compatible endpoint. The recorded [per-query retrieval](../results/m3/retrieval.jsonl), [query log](../results/m3/queries.csv) and [judge verdicts](../results/m3/judge.jsonl) are available for inspection.

```bash
python src/evaluate_m3.py retrieval --out results/cache/m3
python src/evaluate_m3.py answers --out results/cache/m3 --answer-model qwen3:4b
python src/evaluate_m3.py judge --out results/cache/m3 --judge-model llama3.1:8b --judge-provider ollama
python src/evaluate_m3.py summary --out results/cache/m3
```

To add the M4 configurations, pass `--integration MODULE` to `answers`. Export `BENCHMARK_PROMPTS` as a name-to-builder mapping and export `guard_in(question)` and `guard_out(result, sources)` following M2's callback contract. Include the limiter call in `guard_in` for the guarded comparison. Use a new output directory and rerun the judge and summary for the expanded matrix. Manual audit labels are tied to the recorded replies by digest. Use `--audit results/m3/manual_audit.jsonl` when summarizing the committed run.

## A6 · Contribution and lesson

Abijith (2025paml617) prepared the golden set and split, ran the E5 and E6 evaluations, inspected failures, and wrote these report sections. A source page can rank highly while the relevant row or label is missing from the excerpts the model sees. Evaluating page retrieval, answer correctness, and cited support separately gives an actionable diagnosis.

For the group demo, show the same question through retrieval, answer and judge using `b03`, then use `b17` to show how wrong-page ranking causes a different failure. Finish with the uncached and cached consistency rows and the paired chunk-versus-page token comparison.
