# Part B: Versioned Prompt Registry (individual, 8 marks)

Each student keeps their complete Part B submission in their own folder, named by BITS ID:

```
part-b/
├── README.md                  # this file
├── 2025paml541/               # one folder per student
└── <bits-id>/
```

Inside your folder, follow the structure required by Section 4.7 of the assignment, so the folder can be zipped
and submitted on its own:

```
part-b/<bits-id>/
├── README.md              # setup + ONE command to reproduce evaluation
├── requirements.txt
├── registry/
│   ├── prompts/*.yaml     # >=4 prompts, versioned
│   └── registry.py        # load / get / list / render API
├── schemas/*.py           # Pydantic v2 input/output models
├── data/
│   ├── golden_set.jsonl   # >=20 checked cases
│   └── DATA_STATEMENT.md
├── eval/
│   ├── evaluate.py
│   ├── metrics.py
│   └── results/           # per-case logs + summary CSV per model
├── models/config.yaml     # endpoints, quantisation, params per model
├── token_count.py         # proves >=4,000 tokens
└── report.pdf             # <= 8 pages
```

Rules:

* Part B is **individual**. Prompts, business rules, golden set and analysis must be your own work; golden sets
  copied between students get zero for that component. Only edit your own folder.
* Use **open-weight models only** (Qwen, DeepSeek, gpt-oss-20b), at least one from each family.
* Mask or anonymise all PII, client names, financial figures and secrets before committing.
* Never commit API keys: keep them in environment variables or a git-ignored `.env` file.
* Work on your own branch (`<bits-id>-<name>`) and open a pull request into `main`.
