<h1 align="center">lgpact</h1>

<p align="center"><b>Build LangGraph agents under contract, and keep paused threads safe through every change.</b></p>

<p align="center">
  <a href="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml"><img src="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-3776ab" alt="Python 3.11 to 3.14">
  <img src="https://img.shields.io/badge/LangGraph-StateGraph%20%2B%20prebuilt%20agents-1c3c3c" alt="LangGraph StateGraph and prebuilt agents">
  <img src="https://img.shields.io/badge/runs-offline%20%C2%B7%20no%20LLM%20in%20the%20gate-2e7d32" alt="Runs offline, no LLM in the gate">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center"><a href="README.fr.md">Version française</a> · <a href="#build-an-agent">Build an agent</a> · <a href="docs/rules.md">Rules</a> · <a href="docs/contrat.md">Agent contract</a> · <a href="#scope">Scope and limits</a></p>

<p align="center"><img src="docs/img/gate.svg" alt="Animated terminal: lgpact diff closes the CI gate on a renamed node, lgpact migrate writes the additive fix, the fixed branch reopens the gate" width="900"></p>

## The problem

A LangGraph agent that asks a human for approval pauses on `interrupt()`. The thread waits in the checkpointer for hours or days. Meanwhile, you deploy a new version of the graph. Two ordinary changes then break those threads:

**1. Rename the node a thread is paused on.** With LangGraph 1.3.3, the resumed thread ends without running the step, without an error, and the human's answer is lost:

```text
$ uv run --with "langgraph==1.3.3" python demo/paused_threads.py
same graph                               answer=approved  emails_sent=2
node renamed review -> approve           answer=LOST      emails_sent=1
renamed + old name kept (lgpact migrate) answer=approved  emails_sent=2
state key 'note' removed                 answer=approved  emails_sent=2
```

**2. Put a side effect before `interrupt()`.** On resume, LangGraph replays the node from the start, so the side effect runs twice (`emails_sent=2` above: one email when the thread paused, one more on resume). That is an email, a payment or a billed query sent twice. LangGraph [documents it](https://docs.langchain.com/oss/python/langgraph/interrupts#side-effects-called-before-interrupt-must-be-idempotent). Nothing stops it in review.

Tests rarely catch either: they start fresh threads, not threads paused by the previous version.

A third failure needs no deployment at all:

**3. Misspell a tool name in the approval list.** In a `create_agent` agent, approval is set by tool name. If the tool is `send_email` and the list says `sendEmail`, LangChain 1.7.0 raises no error, the agent never pauses, and the email leaves without approval:

```text
$ uv run --with "langchain==1.7.0" --with "langgraph==1.3.3" python demo/misspelled_approval.py
approval on send_email   paused=yes  emails_sent=0
approval on sendEmail    paused=NO   emails_sent=1
```

lgpact closes the gate on it (LGA205, human approval set on a tool the agent does not have).

## What lgpact does

- **`lgpact diff`** compares the pull request with its base. It rebuilds both graphs from source, without running your code, and closes the gate (exit 1) on what breaks paused threads: a node removed or renamed, a state key renamed or narrowed, a reducer changed, a side effect moved before `interrupt()`. Only **new** findings close the gate: existing debt is reported, not blocking.
- **`lgpact diff --threads`** also reads your checkpointer (SQLite or Postgres, read-only) and counts the threads this change would lose right now: "6 running threads are waiting on node `review`, 4 of them for a human answer". It reports counts per node, never thread ids or conversation content.
- **`lgpact migrate`** writes the additive fix: keep the old node name as an alias for paused threads, with a dated waiver to remove it once they are done. The third line of the output above is that fix.
- **`lgpact check`** audits a whole project, `StateGraph` graphs and prebuilt agents (`create_agent`, `create_react_agent`, `create_deep_agent`): replay, human approvals that never trigger, personal data in checkpoints and traces, graph hygiene, vulnerable `langchain*`/`langgraph*` versions. 32 deterministic rules with stable codes (`LGA201`).
- **The agent contract** (`[contrat]` in `lgpact.toml`) declares which side effects the agent may produce, which need human approval or an idempotency key, which state keys hold personal data and for how long. `lgpact` checks the code against it, and six skills for coding agents write and maintain it, starting with [building a new agent](#build-an-agent).

<p align="center"><img src="docs/img/contrat.en.svg" alt="The agent contract at the centre: create, adopt and change write it; evaluate, the CI gate and explain read it or enforce it" width="860"></p>

## Build an agent

lgpact also helps you **start** a LangGraph agent, so that it is born with the guarantees the gate checks instead of being fixed afterwards. This is done by **`lgpact-create`**, a skill for coding agents (Claude Code, Pi, or any agent that reads the `SKILL.md` format). There is no `lgpact create` command: the coding agent does the work, lgpact checks the result.

**Install the skills** (copies them to `~/.claude/skills/` and `~/.pi/agent/skills/`):

```bash
git clone https://github.com/andrami-pro/lgpact && cd lgpact && make install-skills
```

**Then ask your coding agent**, in your own words or with `/lgpact-create` in Claude Code:

```text
Build me a LangGraph agent that approves expense claims, with a manager in the loop.
```

**What happens, in order.** No code is written before you accept the contract.

| Step | What the skill does |
|---|---|
| 1. Interview, in four rounds | **Business**: who uses the agent, which actions touch the outside world and what happens if one runs twice, which personal data passes through. **Control**: who approves each action, what happens on refusal, how long a thread may stay paused. **Shape**: workflow or tool loop, checkpointer and retention, model. **Proof**: which evals the contract requires. Each question comes with a recommended answer you can accept with "yes". |
| 2. Check the API | Reads the current LangChain docs and the installed packages before writing, on the points where a model's memory is often outdated (resume, checkpoint retention, trace masking). |
| 3. Write the contract | `[contrat]` in `lgpact.toml`: side effects, approvals, idempotency, personal data, retention. Decisions with no contract field go to a "Decisions" section of the project README. |
| 4. Write the skeleton | One node per responsibility; every approved action runs in its own node **after** the `interrupt()`; idempotency keys; a tested purge if the checkpointer has no TTL; `lgpact diff` in CI. |
| 5. Prove it | Tests of the real graph path with a fake model (nothing runs before approval, an approved action runs once after resume), a check that personal data does not reach LangSmith traces, `lgpact check` open with no waiver, and a deliberate break (effect moved before `interrupt()`) that must close the gate. |

The skill answers in your language; the skill files themselves are written in French. Evals with a real model are a separate step (`lgpact-eval`, [Harbor](https://github.com/harbor-framework/harbor) tasks) and need a model key and Docker; the skill says so when they were not run.

**After that, the same contract guards every change.** Creating and guarding are one tool:

```text
lgpact-create   interview → contract → skeleton → tests, gate open
lgpact-change   contract first → code → lgpact diff → lgpact migrate while threads are paused
CI              lgpact diff on every pull request: a new blocking finding closes the gate
```

Already have an agent? `lgpact-adopt` reads your code, proposes the contract, and your team confirms it line by line.

## Found in LangChain's own course

lgpact was run on [`langchain-ai/agents-from-scratch`](https://github.com/langchain-ai/agents-from-scratch) (commit `603fc7a`), the official course whose email assistant uses `interrupt()` for human review. In `interrupt_handler`, `tool.invoke` runs in the same `for tool_call in ...` loop as `interrupt()`. When the model proposes two reviewed tool calls in one message, the first tool (for example `write_email`) runs again when the node resumes for the second review: **LGA201**, blocking. Full report: [demo/public/rapport-agents-from-scratch.md](demo/public/rapport-agents-from-scratch.md).

This is a finding on a teaching repository, not a criticism of it. It shows the class of bug lgpact is built for, on code written by the LangGraph team.

## Quick start

```bash
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact check path/to/project
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact diff --base origin/main
```

Python 3.11+. Run lgpact on a Python at least as recent as your project's: a file whose syntax is too new cannot be read, and LGA003 says so. lgpact never imports your project: no dependencies, secrets or network needed (except `pip-audit` for LGA501, reported as *not verified* offline, never as a false green). Output is in English; `--lang fr` switches to French.

**In CI**, on every pull request:

```yaml
permissions:
  contents: read
  security-events: write   # SARIF upload to code scanning
jobs:
  lgpact:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: andrami-pro/lgpact@v0
```

The Action compares the PR with its base branch, writes the Markdown report to the job summary and uploads SARIF. Inputs: `path`, `base`, `config`, `args`, `upload-sarif`, `fail-on-gate`. Output: `porte` (`ouverte` / `fermee`).

**Against the threads you really have**, before a deployment, with a Postgres account limited to `SELECT`:

```bash
export CHECKPOINT_DB=postgresql://...
uvx --from "lgpact[postgres] @ git+https://github.com/andrami-pro/lgpact" lgpact diff --base origin/main --threads env:CHECKPOINT_DB
```

It also finds threads that an earlier rename already left stuck. They are still in the database, and they run again if you put the old node back and the human answers again. Zero threads found does not open a gate that the code closed: the database may belong to another environment. Details: [docs/contrat.md](docs/contrat.md) (in French).

## How it works

<p align="center"><img src="docs/img/fonctionnement.en.svg" alt="Repository and base revision, static AST reading, graph model and contract, 32 deterministic rules in 8 families, gate with exit 0 or 1, reports" width="860"></p>

Nothing in your project is run. lgpact parses the Python files, rebuilds each `StateGraph` (nodes, edges, state keys, reducers, interrupts, checkpointer), reads the tools, human approval and checkpointer of prebuilt agents, reads the base revision with `git archive` for `diff`, applies the rules and returns an exit code CI can act on (0 gate open, 1 gate closed, 2 usage error, 3 stopped with no verdict). No model takes part in the gate: the same code gives the same result ([ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md)).

Reports: `terminal`, `markdown` (a technical part, a part for the product owner and DPO, and a Mermaid diagram of each graph with the affected nodes highlighted), `json` (stable schema) and `sarif`.

<details>
<summary><b>The 32 rules</b></summary>

| Family | Rules | Blocking by default |
|---|---|---|
| Compatibility (`diff`) | LGA101 node removed or renamed · LGA102 state key removed or renamed · LGA103 type narrowed or key became required · LGA104 reducer changed · LGA105 edge removed towards an interrupting node · LGA106 running threads on a node this version does not have (`--threads`) | 101, 103, 104 · 102 for a rename · 106 when this change removes the node |
| Replay | LGA201 side effect before `interrupt()` (or in the same loop) · LGA202 interrupt without checkpointer · LGA203 side effect without idempotency key · LGA204 sensitive side effect without human approval upstream · LGA205 human approval set on a tool the agent does not have | 201, 202 · 205 when the name is a misspelled tool |
| Personal data | LGA301 personal data persisted without purge · LGA302 persistent checkpointer without retention · LGA303 traces without masking · LGA304 raw results in logs · LGA305 personal data passed to `interrupt()` with tracing on | 301, 302 |
| Graph hygiene | LGA401 cycle without guard · LGA402 unreachable node · LGA403 no path to END · LGA404 conditional edge without `path_map` · LGA405 cycle without `recursion_limit` | none |
| Dependencies | LGA501 `langchain*`/`langgraph*` version with a known advisory | critical only |
| Presence | LGA601 no eval set · LGA602 evals not in CI · LGA603 no telemetry · LGA604 hard-coded model class · LGA605 contract effect without an eval | none |
| Contract | LGA701 side effect not declared in the contract · LGA702 declared effect not found in the code | none |
| Configuration | LGA001 waiver without justification · LGA002 waiver that matches nothing · LGA003 part of the project not audited | 001 · 003 when an agent file or a compared graph could not be read |

Every rule, with its explanation and fix: [docs/rules.md](docs/rules.md), or `lgpact explain LGA201`.

</details>

<details>
<summary><b>The agent contract and the six skills</b></summary>

```toml
[contrat]
agent = "expenses"
objectif = "Approve expense claims with a human in the loop."
duree_fil_jours = 30            # how long a thread can stay paused

[[contrat.effets]]
appel = "payments.refund"
approbation = true              # needs an interrupt() upstream on every path
idempotent = false              # needs an idempotency key
sensible = true

[contrat.donnees]
cles_personnelles = ["employee", "amount", "comment"]
retention_jours = 30
traces_masquees = true
```

`lgpact contract` proposes a contract from existing code, or compares the contract with the code. The skills, in the `SKILL.md` format shared by Claude Code and Pi (`make install-skills`):

| Skill | When |
|---|---|
| `lgpact-create` | Build a new agent: interviews you on side effects, approvals, personal data and thread lifetime, then writes the contract and a skeleton that passes the gate |
| `lgpact-adopt` | Put an existing project under contract: lgpact proposes, the team confirms line by line |
| `lgpact-change` | Add a tool, rename a node, change the state: contract first, then code, then the migration |
| `lgpact-eval` | Derive the evals the contract requires and run them as [Harbor](https://github.com/harbor-framework/harbor) tasks, including graphs that pause on `interrupt()` |
| `lgpact-audit` | Run the audit and walk through the findings |
| `lgpact-explain` | Explain one finding from the actual code and propose a minimal fix |

Contract keys are in French (`approbation`, `cles_personnelles`), like the configuration; see [docs/contrat.md](docs/contrat.md).

</details>

<details>
<summary><b>Configuration, waivers, GitLab CI and pre-commit</b></summary>

`[tool.lgpact]` in `pyproject.toml`, or `lgpact.toml`:

```toml
[tool.lgpact]
exclure = ["notebooks/**"]

[tool.lgpact.gravites]
LGA204 = "bloquant"        # bloquant | avertissement | desactivee

[[tool.lgpact.derogations]]
regle = "LGA402"
endroit = "review"          # file, file:line, node, state key, or glob
justification = "Old node name kept for paused threads; remove after 2027-01-31."
auteur = "agents team"
date = "2026-12-14"
```

A waiver without a justification is itself a blocking finding (LGA001). Applied waivers are printed in every report.

**GitLab CI**:

```yaml
lgpact:
  image: python:3.12
  script:
    - pip install "lgpact[deps] @ git+https://github.com/andrami-pro/lgpact"
    - git fetch origin "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
    - lgpact diff --base "origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME" --report sarif=gl-sast-lgpact.sarif --report markdown=lgpact.md
  artifacts:
    when: always
    paths: [lgpact.md, gl-sast-lgpact.sarif]
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```

**pre-commit**:

```yaml
- repo: https://github.com/andrami-pro/lgpact
  rev: v0.2.4
  hooks:
    - id: lgpact
```

</details>

## Scope

lgpact is most useful for teams running `StateGraph` agents with `interrupt()` and a persistent checkpointer, where approval threads outlive deployments. It also checks human approval in prebuilt agents. Be clear about what it does not do:

- **Prebuilt agents are read in part.** In `create_agent`, `create_react_agent` and `create_deep_agent`, lgpact checks the tools, the human approval (`interrupt_on`) and the checkpointer. It does not read your own middleware, tools from an MCP server or another package, or the data the agent persists, and `lgpact diff` does not compare these agents.
- **It does not read the functional API** (`@entrypoint`, `@task`). In both cases LGA003 says what was not checked instead of reporting a false green.
- **It misses one double run.** When a tool acts, then calls a subagent that pauses for approval, the resume runs the tool from the start and its action happens twice. Put the action after the subagent call, or in a separate tool.
- **Side effects are recognised by name** (HTTP, email, queries, payments, writes, in English, French and Spanish), or by the library they come from (HTTP clients, SQL databases, Stripe, Twilio, Slack, AWS, GitHub, Jira, Notion). Calls it does not know are missed; the contract lets you declare them.
- **`check` on a project for the first time is noisy**: on 12 public LangGraph projects, version 0.2.4 reported between 0 and 113 findings, with a median of 16, nearly all warnings (dependency advisories not counted). In CI, use `diff`: only new findings close the gate.
- **`--threads` depends on LangGraph's storage format.** It is checked against LangGraph 0.3 to 1.3. Threads written by 0.2, or encrypted in SQLite, are counted as not readable, and threads of prebuilt agents are counted but not compared.
- Static analysis: graphs assembled from runtime data can be incomplete. No defect is guessed from what cannot be resolved: LGA003 reports it, and closes the gate when an agent file could not be read or when `diff` can no longer find the base's nodes. `--import` (opt-in, runs your code) can fill the gaps.

## Development

```bash
uv sync --all-extras
make gate     # ruff, pytest, and lgpact on its own demo scenario
```

`demo/scenario_migration/generer.sh` rebuilds the repository used in the animation above: the branch `cassante` renames a node and closes the gate, the branch `additive` makes the same change with the migration and keeps it open. The animation and captures are generated from real output by `docs/img/animer.py` and `docs/img/captures.py`.

Design decisions: [ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md) deterministic rules, no model in the gate · [ADR 0004](docs/adr/0004-creer-adopter-garder-sous-contrat.md) build under contract and guard, no code generator in the CLI · [ADR 0003](docs/adr/0003-lecture-statique-par-defaut.md) static reading by default.

License: MIT.
