# PCAM ZG516 Applied Generative AI: Assignment 2

Shared repository for both parts of Group Major Project / Assignment 2.

| Folder | Part | Mode | Contents |
|---|---|---|---|
| [`part-a/`](part-a/) | **Part A**: Multimodal Document Retrieval System (12 marks) | Group | Corpus, ingestion, retrieval, prompting, evaluation, notebook, report material |
| [`part-b/`](part-b/) | **Part B**: Versioned Prompt Registry with Schema-Validated Evaluation (8 marks) | Individual | One folder per student, each laid out as the Part B deliverable repo |

Each part is self-contained: its own `README.md`, `requirements.txt`, code and data. Run commands from inside
the part's folder (or, for Part B, the student's folder).

## Part A at a glance

* Team plan (roles, schedule, dependencies, conventions, checklist): [`PART_A_GROUP_PLAN.md`](PART_A_GROUP_PLAN.md).
* Start here: [`part-a/README.md`](part-a/README.md), with setup for Colab, macOS, Windows and Linux.
* Notebook: [`part-a/notebooks/m1_ingestion.ipynb`](part-a/notebooks/m1_ingestion.ipynb)
  ([open in Colab](https://colab.research.google.com/github/2025paml541-beep/applied-genai-assignment2/blob/2025paml541-karthik/part-a/notebooks/m1_ingestion.ipynb)).

## Part B at a glance

* Each student works only in `part-b/<bits-id>/`. See [`part-b/README.md`](part-b/README.md).
* Prompts, business rules, golden set and analysis must be each student's own work; do not edit or copy
  another student's folder.

## Working together

* `main` is protected by convention: nobody commits to it directly.
* Each member works on their own branch, named `<bits-id>-<name>` (e.g. `2025paml541-karthik`), and opens a pull
  request into `main` when a piece of work is ready.
* Part A changes stay inside `part-a/`; Part B changes stay inside your own `part-b/<bits-id>/` folder. This keeps
  pull requests small and avoids merge conflicts.
* Large or rebuildable files (PDFs, figure images, extra indexes, virtual environments) are git-ignored; see
  `.gitignore`.
