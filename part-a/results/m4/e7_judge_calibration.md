# Judge calibration: openai/gpt-oss-120b (M4)

M3's 12 hand-labelled calibration cases (`data/judge_calibration.jsonl`), M3's frozen judge prompt. Agreement: **correctness 12/12, faithfulness 12/12** (M3's llama3.1:8b judge: 8/12 and 8/12).

| id | qid | candidate | expected correct | judge correct | expected faithful | judge faithful | reason |
|---|---|---|---|---|---|---|---|
| 01 | b02 | Microsoft Marketplace [azure_006 p.2]. | True | True | True | True | The candidate correctly identifies Microsoft Marketplace as the Azure equivalent of AWS Marketplace, and the cited evide |
| 02 | b02 | Azure DevOps [azure_006 p.2]. | False | False | False | False | The candidate answers 'Azure DevOps', which does not match the reference 'Microsoft Marketplace' as the Azure equivalent |
| 03 | b02 | Microsoft Marketplace. | True | True | False | False | The answer correctly identifies the Azure equivalent as Microsoft Marketplace, matching the reference, but provides no c |
| 04 | b03 | AWS CodeBuild [gcp_006 p.1]. | False | False | True | True | The answer only mentions AWS CodeBuild, omitting the other AWS services (CodeDeploy, CodePipeline) and the Azure offerin |
| 05 | b03 | AWS CodeBuild, AWS CodeDeploy and AWS CodePipeline, along with Azure D | True | True | True | True | The candidate lists AWS CodeBuild, CodeDeploy, CodePipeline and Azure DevOps, GitHub Enterprise, matching the reference  |
| 06 | f02 | AWS Transit Gateway [aws_124 p.1]. | True | True | True | True | The candidate correctly identifies AWS Transit Gateway as the service linking workload VPCs to the egress VPC with the N |
| 07 | f02 | The Amazon CloudWatch event [aws_123 p.1]. | False | False | False | False | The candidate answer does not name the service that connects workload VPCs to the egress VPC (AWS Transit Gateway) and p |
| 08 | t14 | I could not find this in the indexed cloud architecture documents, so  | False | False | False | False | The candidate does not provide the answer (Amazon Kinesis Data Streams) and offers no supporting citation, thus it is ne |
| 09 | t14 | Amazon Kinesis Data Streams [aws_000 p.1]. | True | True | False | False | The candidate correctly names Amazon Kinesis Data Streams, matching the reference, but the provided citation does not co |
| 10 | t14 | Amazon Kinesis Data Streams [aws_000 p.1]. | True | True | True | True | The candidate correctly identifies Amazon Kinesis Data Streams as the service that streams the search query logs, matchi |
| 11 | b17 | AWS Direct Connect [gcp_006 p.2]. | False | False | True | True | The reference lists both AWS Transit Gateway and AWS Direct Connect, but the candidate mentions only AWS Direct Connect, |
| 12 | t16 | It is the central repository for the organization's data assets [aws_0 | True | True | True | True | The candidate correctly states that the unified data catalog is the central repository for the organization’s data asset |
