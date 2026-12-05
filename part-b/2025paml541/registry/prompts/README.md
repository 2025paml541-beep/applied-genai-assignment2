# Prompts

One YAML file per prompt version: `<prompt_id>@<version>.yaml` (e.g. `triage@1.0.0.yaml`, `triage@1.1.0.yaml`).
A new version is a new file; old versions stay so they can be evaluated side by side.

Required fields:

| Field | Meaning |
|---|---|
| `id`, `version` | Prompt id and semver version (`MAJOR.MINOR.PATCH`) |
| `owner`, `description`, `task_type` | Who owns it, what it does, `extraction` / `classification` / `validation` / `generation` |
| `input_schema`, `output_schema` | Dotted path to the Pydantic classes, e.g. `schemas.triage.TriageInput` |
| `template` | `system:` and `user:` Jinja2 templates. Available variables: the input fields, `input`, `vars.*` (flattened), `few_shots`, `output_json_schema` |
| `vars` | Business rules, policies, routing tables used by the template |
| `few_shots` | List of example input/output pairs |
| `model_variants` | Per model name in `models/config.yaml`: call parameters (`temperature`, `max_tokens`, `reasoning_effort`) and switches (`json_mode`, `strip_think_tags`, `system_suffix`) |
| `default_params` | e.g. `{temperature: 0.0, max_tokens: 512}` |
| `eval` | How outputs are scored: `exact_fields`, `label_fields`, `text_fields` (see `eval/metrics.py`) |
| `changelog`, `created_at` | Version history and date |

See `tests/fixtures/prompts/demo_alert@1.0.0.yaml` for the shape (a harness test fixture, not a real prompt).
