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

The evaluation compares the default chunk-based path and the whole-page baseline. The answer run has 92 baseline replies, with resolved citations in 46/46 chunk replies and 43/46 whole-page replies. The judge used local Ollama `gpt-oss:20b` (MXFP4, low reasoning effort, temperature 0, seed 42) with the shared M3 rubric. M4 used a separately calibrated hosted 120B judge for its own answers.

On the 12 manually labelled [calibration cases](../data/judge_calibration.jsonl), the local judge agreed on **12/12 for correctness** and **10/12 for faithfulness**. In cases 04 (`b03`) and 11 (`b17`), it treated incomplete service lists as unfaithful even though the claims made were supported. This can undercount faithfulness for partial answers.

| Split | Context | Correct | Faithful with resolved citation |
| --- | --- | ---: | ---: |
| All | Chunks | 36/46 (78.3%) | 35/46 (76.1%) |
| All | Whole pages | 39/46 (84.8%) | 31/46 (67.4%) |
| Test | Chunks | 20/26 (76.9%) | 19/26 (73.1%) |
| Test | Whole pages | 21/26 (80.8%) | 19/26 (73.1%) |

All 92 answers received valid verdicts. The test split differed by one correct answer between the two conditions and tied on citation-checked faithfulness. [Per-answer verdicts and calibration records](../results/m3-qwen3-1.7b/judge.jsonl)

## E6 · Latency, consistency and tokens

The benchmark calls the production `answer()` path. The chunk condition uses top five and M2's 1,200-token context budget. The naive condition reconstructs the whole page text of those same hits from the indexed chunks using M2's page baseline. Each question runs chunks first and pages second. The endpoint, index, and tokenizer are warmed before timing. Query latency includes retrieval, prompt construction, answer generation and citation resolution. P50 is the median and P95 is linearly interpolated. Local Qwen token counts use the same accounting for both conditions, and an evidence-gate refusal contributes zero LLM tokens. Judge calls are excluded from the answer timings.

Consistency uses five calls each for a text, table and figure question selected by ID. An identical result has the same answer after whitespace normalization, ordered citations, and refusal status. The LLM response cache is disabled in both conditions. The application answer cache is disabled for one series and starts empty for the other series. A cache hit demonstrates replay behavior. The uncached series tests repeated generation under fixed settings. The Ollama serving layer can still reuse prompt prefixes, so these repeated-call latencies describe a warm service.

| Context | Queries | P50 (s) | P95 (s) | Mean input tokens | Mean output tokens | Mean context tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chunks, default prompt | 46 | 0.49 | 0.75 | 1,073.2 | 40.4 | 816.8 |
| Whole pages, default prompt | 46 | 0.59 | 0.95 | 2,522.2 | 49.1 | 2,297.8 |

Chunk context used **57.4% fewer input tokens** across the 46 pairs. Both warm P95 measurements met the 90-second target. The chunk and whole-page replies averaged 40.4 and 49.1 output tokens, respectively.

| Question | Uncached identical | Cached identical | Cache hits | Uncached latency range (s) | First cached-series call (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| t01 · Text | 5/5 | 5/5 | 4/5 | 0.254–0.394 | 0.258 |
| b03 · Table | 5/5 | 5/5 | 4/5 | 0.167–0.280 | 0.172 |
| f02 · Figure | 5/5 | 5/5 | 4/5 | 0.176–0.295 | 0.182 |

Each replay rounded to 0.000 s at the pipeline's millisecond resolution.

The default E6 run uses the baseline prompt. The M4 report documents the separate guardrail overhead measurements.

## Failure analysis

| Question | Observed failure | Likely cause | Proposed fix and verification |
| --- | --- | --- | --- |
| t03 · Control Tower security OU | The E2 structured BGE-small run missed the gold page. In M3, `aws_050 p.9` ranked eighth and rank one was `aws_056 p.16`. The generation cited a different page. | Similar AWS account governance language appears across multiple documents and pages. The top five contained alternate security-OU guidance. | Inspect the competing sources, expand the accepted evidence if they support all gold facts, and test a title/section-aware reranker on dev. |
| b16 · Cloud Deploy comparison | Gold `gcp_006 p.1` was absent from the top ten. Rank one was `azure_007 p.12`, a different comparison page. | The same cloud services recur across large comparison tables, whose extracted rows compete with adjacent products. | Index individual table rows with headers, then check whether the Cloud Deploy row rises above nearby CI/CD rows. |
| b17 · Cloud Router comparison | Gold `gcp_006 p.2` was absent from the top ten. Rank one was `azure_007 p.15`. | Whole table chunks can match general networking terms and provider names without containing the exact product row. | Boost the exact product name in the product column and retest retrieval and answer completeness for both AWS offerings. |
| t01 · Shield SYN flood mitigation | Gold `aws_080 p.15` ranked third. The chunk reply identified SYN cookies and cited `aws_080 p.11`. | The answer used a different page from the annotated reference. | Verify whether the cited page supports all material claims and add it as accepted evidence if it does. |
| f03 · Workflow API authentication | The figure ranked first. The chunk reply named IAM policies and cited `aws_112 p.1`. The reference names the Cognito user pool. | Related security guidance may have outweighed the component relationships in the diagram. | Preserve the relationships in a figure caption and check whether the model cites the figure and identifies the Cognito user pool. |

## Reproduction

The final M3 answer artifacts are in [results/m3-qwen3-1.7b](../results/m3-qwen3-1.7b/). Ollama served `qwen3:1.7b` at temperature 0 and seed 42. The folder contains the [answers](../results/m3-qwen3-1.7b/answers.jsonl), [query log](../results/m3-qwen3-1.7b/queries.csv) and [benchmark summary](../results/m3-qwen3-1.7b/benchmark_summary.json). The answer-independent [retrieval results](../results/m3/retrieval.jsonl) are in `results/m3/`.

From `part-a/`, install the project requirements and start Ollama with `qwen3:1.7b` and `gpt-oss:20b` available. Use a fresh output directory for a full reproduction.

```bash
python src/evaluate_m3.py retrieval --out results/cache/m3-local-judge
python src/evaluate_m3.py answers --out results/cache/m3-local-judge --answer-model qwen3:1.7b
python src/evaluate_m3.py judge --out results/cache/m3-local-judge --judge-model gpt-oss:20b --judge-provider ollama --judge-url http://127.0.0.1:11434
python src/evaluate_m3.py summary --out results/cache/m3-local-judge --judge-model gpt-oss:20b
```

To grade the recorded answers, use `results/m3-qwen3-1.7b` for the judge and summary commands.

## A6 · Contribution and lesson

Abijith (2025paml617) prepared the golden set and split, ran the E5 and E6 evaluations, inspected failures, and wrote these report sections. A source page can rank highly while the relevant row or label is missing from the excerpts the model sees. Evaluating page retrieval, answer correctness, and cited support separately gives an actionable diagnosis.

For the group demo, show the same question through retrieval, answer and judge using `b03`, then use `b17` to show how wrong-page ranking causes a different failure. Finish with the uncached and cached consistency rows and the paired chunk-versus-page token comparison.
