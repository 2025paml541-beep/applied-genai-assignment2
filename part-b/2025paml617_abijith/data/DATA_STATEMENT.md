# Demo data statement

The records simulate review of failed scheduled batch jobs by operators, duty managers, and release operations. Every event message, run ID, approval ID, and operator ID is fictional. The example rules for write safety, escalation, and separation of duties are demo policy. The fixtures contain no employer records, client names, personal information, credentials, or financial data.

The demo's expected outputs follow the policy in the versioned prompts and schema validators. The builder validates each case input and expected output against every registered version for its stage, enforces distinct IDs and edge-case coverage, and writes a stable JSONL snapshot. The evaluator also renders every case and few-shot example before inference. These checks establish structural validity. The demo labels are synthetic test expectations and have no domain-expert sign-off.

The fixture sources, generated JSONL, and optional inference logs live in this student's folder. The defaults send demo inputs to local Ollama. Before using workplace-derived examples, author and verify the policies and labels, mask sensitive fields before storage or inference, confirm the approved inference environment, and document those decisions in the submission's data handling statement.
