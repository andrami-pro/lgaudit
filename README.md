# lgaudit

**Audit and CI gate for existing LangGraph projects.** lgaudit reads your code without running it, and closes the CI gate when a change would break in-flight threads, replay a side effect after `interrupt()`, keep personal data without a retention policy, or degrade the graph.

[Version française](README.fr.md) · [Rules](docs/regles.md) · [5-minute demo (FR)](docs/demo.md)

> **Status: v0.1, working prototype, ready to pilot.** The rules are deterministic and tested (positive and negative case for each of the 23 rules), and they have been run against a real public LangGraph project. lgaudit is not production-hardened yet: run it in a pilot, read the findings, and send feedback.

## Why

Teams running LangGraph agents in production have good tools to **create** a project (the official LangChain skills and docs) and to **observe** it afterwards (LangSmith, Langfuse). There is no mature, vendor-neutral tool that **audits the code and blocks the merge** before a change breaks production:

1. **Renaming a node or deleting a state key breaks in-flight threads.** A paused thread stores the name of its next node and its state; LangGraph has no version pinning for threads.
2. **`interrupt()` replays the node from the start on resume.** Anything placed before the interrupt (a payment, an email, a billed query, a tool call) runs twice (see langgraph issues #9185 and #7417).
3. **Checkpoints and traces hold personal data** with no retention or masking by default.
4. **Quality and safety signals are missing in CI**: evals not wired, telemetry not configured, vulnerable `langchain*`/`langgraph*` versions.

lgaudit turns those risks into **23 deterministic rules** with stable codes (`LGA201`), a gate (exit code 0 open, 1 closed, 2 usage error), and reports for both engineers and non-technical readers (PO, DPO). Findings, messages and reports are in French (the domain vocabulary is defined in [GLOSSARY.md](GLOSSARY.md)); rule codes are stable and language-neutral.

## Install

```bash
pip install "lgaudit[deps] @ git+https://github.com/andrami-pro/lgaudit"
# or, without installing:
uvx --from "git+https://github.com/andrami-pro/lgaudit" lgaudit --help
```

Python 3.11+. lgaudit never imports your project: it does not need your dependencies or secrets. The `deps` extra installs `pip-audit` for rule LGA501.

## Use

```bash
lgaudit check                         # audit the current folder
lgaudit check path/to/project --format markdown --sortie rapport.md
lgaudit diff --base origin/main       # compare the working tree with main: compatibility rules + all other rules
lgaudit diff --base v1.2 --head v1.3  # compare two revisions (extracted with git archive; the working tree is not touched)
lgaudit rules                         # list the rules
lgaudit explain LGA201                # long explanation of a rule
```

Report formats: `terminal` (default), `markdown` (French report with a technical part, a part for the PO and DPO, and a Mermaid diagram of each graph with affected nodes highlighted), `json` (stable schema, `"schema": 1`), `sarif` (GitHub/GitLab code scanning). Write several at once with `--rapport sarif=lgaudit.sarif --rapport markdown=lgaudit.md`.

Other options: `--config FILE`, `--exclure GLOB`, `--sans-reseau` (no network: LGA501 reported as "not verified", never a false green), `--sans-dependances`, `--import` (complete the static model by importing compiled graphs, which **runs** your code; opt-in only).

## What it checks

| Family | Rules | Blocking by default |
|---|---|---|
| Compatibility (`diff` only) | LGA101 node removed or renamed · LGA102 state key removed · LGA103 type narrowed or key became required · LGA104 reducer changed · LGA105 edge removed towards an interrupting node | 101–104 |
| Replay | LGA201 side effect before `interrupt()` (or in the same loop) · LGA202 interrupt without checkpointer · LGA203 side effect without idempotency key · LGA204 sensitive side effect without human approval upstream | 201, 202 |
| Personal data | LGA301 personal-data state key persisted without purge · LGA302 persistent checkpointer without retention (incl. LangGraph Platform without `checkpointer.ttl`) · LGA303 traces without masking · LGA304 raw results written to logs | 301, 302 |
| Graph hygiene | LGA401 cycle without counter · LGA402 unreachable node · LGA403 no path to END · LGA404 conditional edge without `path_map` · LGA405 cyclic graph without explicit `recursion_limit` | — |
| Dependencies | LGA501 `langchain*`/`langgraph*` version with a known advisory (via pip-audit; blocking if critical) | critical only |
| Presence | LGA601 no eval set · LGA602 evals not run in CI · LGA603 no telemetry · LGA604 hard-coded provider model class | — |

Full text of every rule, with the suggested fix: [docs/regles.md](docs/regles.md).

## Example: the official `agents-from-scratch` course

lgaudit was run on [`langchain-ai/agents-from-scratch`](https://github.com/langchain-ai/agents-from-scratch) (MIT, commit `603fc7a`), an official LangChain course with an email assistant that uses `interrupt()` for human review and is deployed on LangGraph Platform. Archived report: [demo/public/rapport-agents-from-scratch.md](demo/public/rapport-agents-from-scratch.md). Highlights:

- **LGA201**: in `interrupt_handler`, `tool.invoke` runs inside the same `for tool_call in ...` loop as `interrupt()`. If the model proposes two reviewed tool calls in one message, the first tool (for example `write_email`) runs again when the node resumes for the second review.
- **LGA302 / LGA301**: `langgraph.json` sets no `checkpointer.ttl`, and the state carries `email_input`.
- **LGA501**: the lockfile pins `langchain-core 0.3.63`, affected by a critical serialization advisory (CVE-2025-68664).

These are findings on a teaching repository, not criticism of it: they show what the rules see on real code.

## Configuration

`[tool.lgaudit]` in `pyproject.toml`, or a `lgaudit.toml` file:

```toml
[tool.lgaudit]
exclure = ["notebooks/**"]
cles_sensibles = ["matricule", "numero_agent"]   # extra personal-data key names (LGA301)

[tool.lgaudit.gravites]
LGA204 = "bloquant"        # bloquant | avertissement | desactivee

[[tool.lgaudit.derogations]]
regle = "LGA402"
endroit = "valider"         # file, file:line, node, state key, or file glob
justification = "Old node kept for paused threads; remove after 2027-01-31."
auteur = "agents team"
date = "2026-12-14"
```

A *dérogation* (waiver) without a justification is itself a blocking finding (LGA001); a waiver that no longer matches anything is reported (LGA002). Applied waivers and their justification are printed in every report.

## CI

**GitHub Actions**: compares the pull request with its base branch, writes the Markdown report to the job summary and uploads SARIF to code scanning.

```yaml
permissions:
  contents: read
  security-events: write   # for the SARIF upload
jobs:
  lgaudit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: andrami-pro/lgaudit@v0
```

Inputs: `path`, `base`, `config`, `args`, `upload-sarif`, `fail-on-gate`. Output: `porte` (`ouverte` / `fermee`).

**GitLab CI**:

```yaml
lgaudit:
  image: python:3.12
  script:
    - pip install "lgaudit[deps] @ git+https://github.com/andrami-pro/lgaudit"
    - git fetch origin "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
    - lgaudit diff --base "origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME" --rapport sarif=gl-sast-lgaudit.sarif --rapport markdown=lgaudit.md
  artifacts:
    when: always
    paths: [lgaudit.md, gl-sast-lgaudit.sarif]
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```

**pre-commit**:

```yaml
- repo: https://github.com/andrami-pro/lgaudit
  rev: v0.1.0
  hooks:
    - id: lgaudit
```

## Skills for coding agents

`skills/` holds two skills in the `SKILL.md` format shared by Claude Code and Pi, so they work with any model provider:

- `lgaudit-expliquer`: takes one finding, explains it in French from the actual code, proposes a minimal fix and a ready-to-fill waiver, and edits nothing without consent.
- `lgaudit-auditer`: runs the audit and walks through the findings with you.

`make install-skills` copies them to `~/.claude/skills/` and `~/.pi/agent/skills/`. A run of `lgaudit-expliquer` in Pi with a Mistral model is archived in [demo/pi-mistral/](demo/pi-mistral/).

## Design decisions

- [ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md): rules are deterministic code; a model only explains (reproducible gate, nothing leaves the machine, works when a model provider is not allowed).
- [ADR 0002](docs/adr/0002-auditer-et-garder-pas-creer.md): lgaudit audits and guards existing projects; to create one, use [`langchain-ai/langchain-skills`](https://github.com/langchain-ai/langchain-skills).
- [ADR 0003](docs/adr/0003-lecture-statique-par-defaut.md): static reading by default; `--import` is opt-in.

## Limitations

- Static analysis: a graph built very dynamically (node names from variables, graphs assembled in loops over runtime data) can be incomplete. What cannot be resolved is marked unknown and **never** produces a blocking finding; `--import` can fill gaps.
- Side effects and personal data are recognised by names in the code (French and English vocabularies, extensible for personal data). Expect some false positives and negatives; waivers exist for that.
- LGA501 needs network access (pip-audit queries PyPI/OSV). Without it, the finding says "not verified".
- `create_react_agent` / `create_agent` prebuilt graphs are seen as opaque sub-graphs.

## Development

```bash
uv sync --all-extras
make gate     # ruff, pytest, and lgaudit on its own demo scenario
make regles   # regenerate docs/regles.md from the catalogue
```

`demo/scenario_migration/generer.sh` rebuilds a small git repository where a breaking version (node renamed, key deleted) closes the gate and the same change made additively keeps it open.

License: MIT.
