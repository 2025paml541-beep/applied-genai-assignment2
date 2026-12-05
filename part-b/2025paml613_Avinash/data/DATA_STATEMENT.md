# Data Handling Statement

**Source.** All data in this submission is **synthetic**. No real onboarding request, App ID, AD group, user,
team, cost centre, network detail or internal document left the organisation. The organisation is described
only as a large aerospace manufacturer.

**What is real.** The schema, platform rules, approval tiers and failure modes reflect the design of an internal
multi-tenant AKS platform that the author works on, written from the author's own knowledge of the process.

**What is invented.**
- Every value: App IDs (`APP-#####`), application and team names, AD group names, resource sizes, dates and
  egress destinations.
- Contacts are masked as `user-###@example.org`.
- No financial figures, client names, hostnames, IP ranges, subscription IDs or secrets appear anywhere.

**Ground truth.** The author wrote each case and its expected output by applying the platform's onboarding rules
(section 7 of `docs/B1_use_case.md`), which act as the standard operating procedure. Every expected output is
validated against its Pydantic output schema before it is used.

**Models and secrets.**
- Models are open-weight only. They run locally (Ollama) or on a hosted open-weight endpoint (Groq).
- Synthetic requests are the only data sent to the hosted endpoint.
- API keys are kept in a git-ignored `.env` file and never committed.
