# E3: retrieval design (text-only baseline vs multimodal, hybrid and metadata-aware)

Queries: `data/dev_queries.jsonl` (35 questions). Hit = gold document and page in the retrieved chunk. k = 10, at most 2 chunks per page, index `structured__bge-small` (16,706 chunks).

## All questions

| Config | Description | n | R@1 | R@5 | R@10 | MRR@10 | search p50 ms |
|---|---|---|---|---|---|---|---|
| A_text_dense | Text-only baseline: dense, text chunks only | 35 | 0.4 | 0.657 | 0.686 | 0.503 | 40.7 |
| B_text_hybrid | Text-only, hybrid BM25+dense | 35 | 0.486 | 0.686 | 0.714 | 0.568 | 5.5 |
| C_mm_dense | Multimodal (text+table+figure), dense | 35 | 0.6 | 0.886 | 0.943 | 0.72 | 3.6 |
| D_mm_bm25 | Multimodal, BM25 only | 35 | 0.771 | 0.943 | 1.0 | 0.848 | 1.7 |
| E_mm_hybrid | Multimodal, hybrid RRF | 35 | 0.743 | 0.971 | 1.0 | 0.837 | 3.8 |
| F_mm_hybrid_route | Multimodal, hybrid + ontology routing (soft boosts) | 35 | 0.743 | 0.971 | 1.0 | 0.844 | 3.9 |
| G_mm_hybrid_filter | Multimodal, hybrid + hard provider filter | 35 | 0.743 | 0.971 | 1.0 | 0.839 | 4.2 |
| I_mm_hybrid_auto | Multimodal, hybrid + auto routing (provider filter unless comparison, + boosts) | 35 | 0.743 | 0.971 | 1.0 | 0.846 | 3.8 |
| H_mm_hybrid_route_rerank | F + cross-encoder re-ranker (top 30) | 35 | 0.771 | 0.971 | 0.971 | 0.858 | 2443.4 |

## By modality and cross-cloud subset (Recall@5 / MRR@10)

| Config | text R@5 / MRR | table R@5 / MRR | figure R@5 / MRR | cross_cloud R@5 / MRR |
|---|---|---|---|---|
| A_text_dense | 0.846 / 0.628 (n=13) | 0.273 / 0.222 (n=11) | 0.818 / 0.636 (n=11) | 0.778 / 0.546 (n=9) |
| B_text_hybrid | 0.923 / 0.763 (n=13) | 0.273 / 0.227 (n=11) | 0.818 / 0.677 (n=11) | 0.778 / 0.578 (n=9) |
| C_mm_dense | 0.846 / 0.609 (n=13) | 0.909 / 0.739 (n=11) | 0.909 / 0.833 (n=11) | 1.0 / 0.852 (n=9) |
| D_mm_bm25 | 0.846 / 0.73 (n=13) | 1.0 / 0.882 (n=11) | 1.0 / 0.955 (n=11) | 1.0 / 0.917 (n=9) |
| E_mm_hybrid | 0.923 / 0.708 (n=13) | 1.0 / 0.826 (n=11) | 1.0 / 1.0 (n=11) | 1.0 / 0.944 (n=9) |
| F_mm_hybrid_route | 0.923 / 0.708 (n=13) | 1.0 / 0.894 (n=11) | 1.0 / 0.955 (n=11) | 1.0 / 0.944 (n=9) |
| G_mm_hybrid_filter | 0.923 / 0.715 (n=13) | 1.0 / 0.826 (n=11) | 1.0 / 1.0 (n=11) | 1.0 / 0.944 (n=9) |
| I_mm_hybrid_auto | 0.923 / 0.715 (n=13) | 1.0 / 0.894 (n=11) | 1.0 / 0.955 (n=11) | 1.0 / 0.944 (n=9) |
| H_mm_hybrid_route_rerank | 0.923 / 0.823 (n=13) | 1.0 / 0.758 (n=11) | 1.0 / 1.0 (n=11) | 1.0 / 0.926 (n=9) |

## Cross-cloud questions (provider filter vs routing)

| Config | Description | n | R@1 | R@5 | R@10 | MRR@10 | search p50 ms |
|---|---|---|---|---|---|---|---|
| A_text_dense | Text-only baseline: dense, text chunks only | 9 | 0.444 | 0.778 | 0.778 | 0.546 | 40.7 |
| B_text_hybrid | Text-only, hybrid BM25+dense | 9 | 0.444 | 0.778 | 0.778 | 0.578 | 5.5 |
| C_mm_dense | Multimodal (text+table+figure), dense | 9 | 0.778 | 1.0 | 1.0 | 0.852 | 3.6 |
| D_mm_bm25 | Multimodal, BM25 only | 9 | 0.889 | 1.0 | 1.0 | 0.917 | 1.7 |
| E_mm_hybrid | Multimodal, hybrid RRF | 9 | 0.889 | 1.0 | 1.0 | 0.944 | 3.8 |
| F_mm_hybrid_route | Multimodal, hybrid + ontology routing (soft boosts) | 9 | 0.889 | 1.0 | 1.0 | 0.944 | 3.9 |
| G_mm_hybrid_filter | Multimodal, hybrid + hard provider filter | 9 | 0.889 | 1.0 | 1.0 | 0.944 | 4.2 |
| I_mm_hybrid_auto | Multimodal, hybrid + auto routing (provider filter unless comparison, + boosts) | 9 | 0.889 | 1.0 | 1.0 | 0.944 | 3.8 |
| H_mm_hybrid_route_rerank | F + cross-encoder re-ranker (top 30) | 9 | 0.889 | 1.0 | 1.0 | 0.926 | 2443.4 |

## Examples: answer only found once tables/figures are indexed (text-only rank > 5, I rank <= 5)

| qid | modality | question | text-only rank | multimodal + auto routing rank (I) | top-1 (I) |
|---|---|---|---|---|---|
| t10 | text | Which practice areas make up the AWS cost optimization pillar? | miss | 1 | aws_143 p.6 (text) |
| b02 | table | What is the Azure equivalent of AWS Marketplace? | miss | 1 | azure_006 p.2 (table) |
| b04 | table | Which data access control best practices are marked Required in the Data Analytics Lens? | 9 | 3 | aws_073 p.17 (text) |
| b06 | table | In the Generative AI Lens personas table, what is the responsibility of the data/IT admini | miss | 1 | aws_051 p.67 (table) |
| b07 | table | Which AWS services are listed for edge and hybrid compute in the Overview of AWS compute c | miss | 1 | aws_068 p.43 (table) |
| b08 | table | When was the Migrating Oracle E-Business Suite on AWS whitepaper first published? | miss | 1 | aws_083 p.49 (table) |
| b09 | table | What address range does the AppServiceSubnet use in the zone-redundant App Service baselin | miss | 1 | azure_000 p.8 (table) |
| b10 | table | Which AWS service recommends optimal compute resources to reduce cost and improve performa | miss | 2 | aws_068 p.103 (text) |
| b11 | table | When were the Reliability Pillar best practices last updated with new guidance across REL  | miss | 1 | aws_059 p.267 (table) |
| f08 | figure | In the HPC Lens architecture diagram with a Slurm head node, which job queues and file sys | miss | 1 | aws_048 p.21 (figure) |
| f11 | figure | In the SQL-based data processing on Amazon ECS architecture, which subnets and availabilit | miss | 1 | aws_101 p.1 (figure) |

## Questions where the text-only baseline ranks the gold page higher than I (chosen design)

| qid | question | A rank | I rank |
|---|---|---|---|
| t01 | How does AWS Shield mitigate SYN flood attacks before traffic reaches the application? | 2 | 3 |
| t12 | In a Google Cloud landing zone, how is the network deployed for each environment? | 1 | 2 |
| f06 | In the decoupled serverless scheduler architecture, what triggers the Lambda function when | 1 | 2 |

