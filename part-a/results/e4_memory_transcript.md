# E4: multi-turn memory transcript

Model: `qwen3:1.7b` via ollama, temperature 0, seed 42. Retrieval: hybrid + auto routing, k=5. Memory: last 3 turns; follow-ups are rewritten into standalone questions before retrieval; questions about the previous answer's sources are answered from memory.

## C1 cross-cloud service mapping (tables)

| Turn | User | Standalone query (method) | Answer | Sources | Tokens in/out | Latency s |
|---|---|---|---|---|---|---|
| 1 | What is the Azure equivalent of AWS Marketplace? | What is the Azure equivalent of AWS Marketplace? (none) | The Azure equivalent of AWS Marketplace is the Microsoft Marketplace, which provides preconfigured external applications that can be deployed to a single virtual machine (VM) or multiple VMs [azure_007 p.1]. | azure_007 p.1 | 966/37 | 11.381 |
| 2 | And what about Google Cloud? | What is the Google Cloud equivalent of AWS Marketplace? (rule) | The Google Cloud equivalent of AWS Marketplace is Google Cloud Marketplace [azure_007 p.1]. | azure_007 p.1 | 1214/15 | 1.988 |
| 3 | Which document says that, and on what page? | What is the Google Cloud equivalent of AWS Marketplace? (memory) | The previous answer came from: Google Cloud to Azure Services Comparison (azure_007), page 1, https://learn.microsoft.com/en-us/azure/architecture/gcp-professional/services. | azure_007 p.1 | 0/0 | 0.0 |

Control, the same follow-ups **without memory**:

| Turn | User | Answer | Sources |
|---|---|---|---|
| 2 | And what about Google Cloud? | no memory | Google Cloud offers a comprehensive set of services across various categories, including storage, identity security, container services, and more. It provides managed solutions like Cloud NetApp Volumes, Security Hub, and Container-Optimized OS. [gcp_006 p.1], [gcp_006 p.23], [gcp_006 p.16], [gcp_006 p.14] | gcp_006 p.1, gcp_006 p.23, gcp_006 p.16, gcp_006 p.14 | 778 |
| 2 | And what about Google Cloud? | memory + chat history in prompt | The Google Cloud equivalent of AWS Marketplace is the Google Cloud Marketplace, which provides preconfigured external applications that you can deploy to a single virtual machine (VM) or multiple VMs [azure_007 p.1]. | azure_007 p.1 | 1276 |
| 2 | And what about Google Cloud? | **memory, rewrite only (chosen)** | The Google Cloud equivalent of AWS Marketplace is Google Cloud Marketplace [azure_007 p.1]. | azure_007 p.1 | 1214 |
| 3 | Which document says that, and on what page? | no memory | I could not find this in the indexed cloud architecture documents, so I cannot answer it. | - | 0 |
| 3 | Which document says that, and on what page? | memory + chat history in prompt | The previous answer came from: Google Cloud to Azure Services Comparison (azure_007), page 1, https://learn.microsoft.com/en-us/azure/architecture/gcp-professional/services. | azure_007 p.1 | 0 |
| 3 | Which document says that, and on what page? | **memory, rewrite only (chosen)** | The previous answer came from: Google Cloud to Azure Services Comparison (azure_007), page 1, https://learn.microsoft.com/en-us/azure/architecture/gcp-professional/services. | azure_007 p.1 | 0 |

## C2 architecture diagram (figure)

| Turn | User | Standalone query (method) | Answer | Sources | Tokens in/out | Latency s |
|---|---|---|---|---|---|---|
| 1 | In the centralized internet egress architecture, which service connects the workload VPCs to the egress VPC with the NAT gateway? | In the centralized internet egress architecture, which service connects the workload VPCs to the egress VPC with the NAT gateway? (none) | The service that connects the workload VPCs to the egress VPC with the NAT gateway is the AWS Transit Gateway [aws_124 p.1]. | aws_124 p.1 | 1357/28 | 3.944 |
| 2 | What does the NAT gateway in it do? | What does the NAT gateway in the centralized internet egress architecture do? (llm) | The NAT gateway in the centralized internet egress architecture acts as a managed network address translation service, enabling efficient and scalable egress traffic routing for multiple VPCs. It is deployed in the egress VPC to reduce costs by centralizing the NAT functionality [aws_066 p.36]. | aws_066 p.36 | 1597/69 | 15.829 |
| 3 | Is communication between the workload VPCs allowed in that design? | Is communication between the workload VPCs allowed in that design (context: What does the NAT gateway in the centralized internet egress architecture do?) (heuristic) | The design prohibits communication between workload VPCs directly, as inter-VPC traffic is isolated [aws_124 p.1]. The NAT gateway in the centralized internet egress architecture handles egress traffic for all VPCs, but internal workload VPCs communicate via private subnets [aws_124 p.1]. | aws_124 p.1, aws_124 p.1 | 1689/70 | 18.126 |

Control, the same follow-ups **without memory**:

| Turn | User | Answer | Sources |
|---|---|---|---|
| 2 | What does the NAT gateway in it do? | no memory | The NAT gateway in the context of centralized IPv4 egress is a managed network address translation service used to route external traffic from VPCs to the internet [aws_066 p.36]. It allows traffic to look up the public subnet route table and be routed to the internet gateway, enabling inter-VPC communication without direct connectivity [aws_124 p.1]. | aws_066 p.36, aws_124 p.1 | 723 |
| 2 | What does the NAT gateway in it do? | memory + chat history in prompt | The NAT gateway in the centralized internet egress architecture acts as a managed network address translation service, routing all egress traffic from spoke VPCs to the centralized NAT gateways in the egress VPC using Transit Gateway or CloudWAN [aws_066 p.36]. | aws_066 p.36 | 1668 |
| 2 | What does the NAT gateway in it do? | **memory, rewrite only (chosen)** | The NAT gateway in the centralized internet egress architecture acts as a managed network address translation service, enabling efficient and scalable egress traffic routing for multiple VPCs. It is deployed in the egress VPC to reduce costs by centralizing the NAT functionality [aws_066 p.36]. | aws_066 p.36 | 1597 |
| 3 | Is communication between the workload VPCs allowed in that design? | no memory | Communication between the workload VPCs is allowed in this design, as the connectivity model enables inter-VPC communication within a Region [aws_087 p.51]. The architecture uses AWS Transit Gateway to facilitate this communication, ensuring high availability and centralized internet egress. | aws_087 p.51 | 1025 |
| 3 | Is communication between the workload VPCs allowed in that design? | memory + chat history in prompt | Communication between the workload VPCs is not allowed in the design described. The architecture isolates inter-VPC traffic using the NAT gateway and Transit Gateway, ensuring that only egress traffic is permitted [aws_124 p.1]. | aws_124 p.1 | 1846 |
| 3 | Is communication between the workload VPCs allowed in that design? | **memory, rewrite only (chosen)** | The design prohibits communication between workload VPCs directly, as inter-VPC traffic is isolated [aws_124 p.1]. The NAT gateway in the centralized internet egress architecture handles egress traffic for all VPCs, but internal workload VPCs communicate via private subnets [aws_124 p.1]. | aws_124 p.1, aws_124 p.1 | 1689 |

## C3 framework pillar across providers (text)

| Turn | User | Standalone query (method) | Answer | Sources | Tokens in/out | Latency s |
|---|---|---|---|---|---|---|
| 1 | What are the core principles of the Google Cloud reliability pillar? | What are the core principles of the Google Cloud reliability pillar? (none) | The core principles of the Google Cloud reliability pillar include defining reliability based on user-experience goals, setting realistic reliability targets, building highly available systems through resource redundancy, and leveraging horizontal scalability [gcp_002 p.2]. | gcp_002 p.2 | 970/40 | 9.285 |
| 2 | How does AWS describe the same pillar? | What are the core principles of the AWS reliability pillar? (rule) | The core principles of the AWS reliability pillar include automatically recovering from failure, testing recovery procedures, and scaling horizontally to increase availability [aws_059 p.12]. | aws_059 p.12 | 1038/28 | 10.326 |

Control, the same follow-ups **without memory**:

| Turn | User | Answer | Sources |
|---|---|---|---|
| 2 | How does AWS describe the same pillar? | no memory | The question asks how AWS describes the same pillar, but the provided sources do not explicitly mention a "same pillar" concept. The sources discuss different pillars (Reliability, Security, Cost Optimization) and their implementation steps, but there is no reference to describing a "same pillar" in the indexed documents.   I could not find this in the indexed cloud architecture documents, so I cannot answer it. | - | 883 |
| 2 | How does AWS describe the same pillar? | memory + chat history in prompt | The core principles of the AWS reliability pillar include defining reliability based on user-experience goals, setting realistic reliability targets, building highly available systems through resource redundancy, and leveraging horizontal scalability [aws_048 p.46]. | aws_048 p.46 | 1107 |
| 2 | How does AWS describe the same pillar? | **memory, rewrite only (chosen)** | The core principles of the AWS reliability pillar include automatically recovering from failure, testing recovery procedures, and scaling horizontally to increase availability [aws_059 p.12]. | aws_059 p.12 | 1038 |

## Design note

* **Short-term memory** (`memory.ConversationMemory`): a window of the last 3 turns storing the user question, the standalone rewrite, the answer and its citations. Only standalone questions and answers truncated to 400 characters are replayed to the LLM; old retrieved chunks are never re-sent, so memory adds a bounded number of tokens per turn.
* **Follow-up rewriting**: a regex test (pronouns such as *it/that/the same*, openers such as *what about / and*, or a question of 5 words or fewer) decides whether a question depends on the conversation. Only then a few-shot prompt (~200 tokens, 4 examples) asks the LLM for a standalone question, which is what retrieval sees. Without the examples the 1.7B model echoed the follow-up unchanged. If the LLM call fails, a rule-based fallback appends the previous standalone question as context.
* **No chat history in the answering prompt** (default `history_in_prompt=False`): the standalone rewrite already carries the context, so the answer step is stateless. In the first E4 run, sending the history made the model copy its previous answer (C3 turn 2 repeated the Google Cloud principles for AWS); the controls above compare both settings, and leaving history out also saves input tokens.
* **Provider filter on follow-ups**: even without history, C3 turn 2 first cited the Google Cloud page (its heading 'Core principles' matched the wording). Retrieval now uses routing='auto' (a hard `cloud_provider` filter when one provider is named and the question is not a comparison; see E3 config I), so an AWS question can only cite AWS documents.
* **Source questions** (*which document / page / citation*) are answered from the citations stored in memory: no retrieval and no LLM call.
* **Long-term memory** (`memory.AnswerCache`, `answer(..., use_cache=True)`): final answers keyed by the normalised standalone question, model, prompt variant and retrieval settings; a repeat costs 0 LLM tokens and returns the identical answer. The LLM client has a second, request-level cache (`LLM_CACHE=1`). Both are off by default so experiments measure real model calls.
