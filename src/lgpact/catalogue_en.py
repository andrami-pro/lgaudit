"""English texts of the rule catalogue, by code. Fields: titre, courte, longue, correction, pour_po.

Contract and configuration keys (`approbation`, `donnees.cles_personnelles`, `[gravites]`…), machine
values (`"bloquant"`) stay as written. lgpact reads the `Task.md` marker in both forms:
`Contract effect: <call>` or `Effet du contrat : <call>`.
"""

TEXTES: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------------ configuration
    "LGA001": {
        "titre": "Waiver without a justification",
        "courte": "A waiver must say why the rule does not apply here.",
        "longue": "A waiver is a written team decision: it turns a rule off at one precise place. Without a "
        "justification, nobody can review the decision or know when to remove it. So lgpact rejects a "
        "waiver whose `justification` field is empty: it closes the gate instead of opening it.",
        "correction": 'Add `justification = "…"` (ideally with `auteur` and `date`) to the waiver, or delete it.',
        "pour_po": "An exception to a safety rule was granted with no written explanation.",
    },
    "LGA002": {
        "titre": "Waiver that covers no finding",
        "courte": "This waiver no longer applies to anything: it can be removed.",
        "longue": "A waiver that matches no finding is often left over from an old problem that was fixed, "
        "or a typo in `regle` or `endroit`. Leaving it in place would hide a real future finding at the "
        "same spot.",
        "correction": "Delete the waiver, or fix its rule code or its location.",
        "pour_po": "An exception that no longer serves any purpose is still in the configuration.",
    },
    "LGA003": {
        "titre": "Part of the project not audited",
        "courte": "lgpact could not read this part of the agent: the absence of findings there proves nothing.",
        "longue": "lgpact models graphs built with `StateGraph`. It does not read the functional API "
        "(`@entrypoint`, `@task`) or a graph where no node could be resolved. In prebuilt agents "
        "(`create_agent`, `create_react_agent`, `create_deep_agent`) it reads the tools, the human approval "
        "and the checkpointer; “agent read in part” says what it missed: tools from another package or an "
        "MCP server, the project's own middleware, a computed `interrupt_on`, and the data a persistent "
        "checkpointer keeps. A checkpointer received as a "
        "parameter is traced back to where the project builds it (calls outside tests, a value returned by "
        "a project function, the parameter's annotation); when that trail ends, the “unidentified "
        "checkpointer” finding says that LGA301 and LGA302 could not apply to the graph. When the project "
        "imports langgraph, langchain or deepagents but no graph is read, no replay, data or hygiene rule "
        "applies: the gate stays open with nothing checked. This finding says so, in every report format. "
        "With a contract, two more cases: “declared effect not verified”, when a contract effect (`appel` "
        "or `outil`) exists in the code but could not be tied to any node, and so to no replay rule; and "
        "“tool not verified”, when a tool declared `approbation = true` or `idempotent = false` goes "
        "through a call lgpact cannot decide on (an unreadable tool list or name filter, `interrupt()` "
        "inside a branch, a tool body outside the project). It is a warning, except in two cases where an "
        "open gate would be a false green, and where it blocks: an agent file could not be read (syntax "
        "rejected by the Python running lgpact, file too large); or, in `lgpact diff`, a graph can no "
        "longer be read in full and nodes from the base cannot be found in it. Set "
        '`[gravites] LGA003 = "bloquant"` to make it block in every case, so that CI rejects a partial '
        "audit.",
        "correction": "Check this part by hand (side effects before `interrupt()`, checkpointer, retention), "
        "or write it with `StateGraph` so lgpact can read it. For an unidentified checkpointer: annotate "
        "the parameter with its class (`PostgresSaver`, `InMemorySaver`) or build it in a project "
        "function. Once checked, add a justified waiver.",
        "pour_po": "Part of the agent was not checked by the tool: a report with no alerts does not cover it.",
    },
    # ------------------------------------------------------------------ compatibility
    "LGA101": {
        "titre": "Node removed or renamed",
        "courte": "Threads paused on this node will not be able to resume.",
        "longue": "A running thread saves the name of the next node to run in its checkpoint. If that node "
        "disappears (removed or renamed), the resume fails: the LangGraph documentation acknowledges there "
        "is no version pinning and no index of running threads. Threads waiting for a human are hit first.",
        "correction": "Keep the old node until running threads finish (it can redirect to the new one), or "
        "migrate the threads before deploying, then remove it in a later release. "
        "`lgpact migrate --base REF` writes the snippet to add.",
        "pour_po": "Conversations in progress (for example, waiting for approval) will be stuck after the release.",
    },
    "LGA102": {
        "titre": "State key removed or renamed",
        "courte": "Existing checkpoints still hold this key; the code no longer knows it.",
        "longue": "Removing a key is compatible for LangGraph: a resumed thread ignores the old value and "
        "the graph carries on (“Graph migrations” docs, checked with LangGraph 1.3.3). The risk is a rename, "
        "seen as a removal followed by an addition: running threads keep the value under the old name, and a "
        "node that reads the new key finds it empty or fails (`KeyError`). Hence a warning for a removed key, "
        "and a blocking finding for a renamed one: a single key removed and a single key added with the "
        "same type. If it is not a rename, add a waiver; `[gravites]` sets one severity for both cases.",
        "correction": "Add the new key next to the old one, read both during the transition, then remove the "
        "old one once no thread uses it. `lgpact migrate --base REF` writes the key to declare again.",
        "pour_po": "If a piece of information was renamed, conversations in progress may lose it.",
    },
    "LGA103": {
        "titre": "Key type narrowed or key made required",
        "courte": "Values already saved may no longer be valid.",
        "longue": "If a key's type accepts fewer values than before (for example `str | None` becomes `str`), "
        "or an optional key becomes required, a resumed thread can carry a value, or a missing value, that "
        "the new code rejects (Pydantic validation, `KeyError`).",
        "correction": "Widen the type rather than narrow it, give it a default value, or migrate the checkpoints.",
        "pour_po": "Conversations in progress may fail to resume because of a format change.",
    },
    "LGA104": {
        "titre": "Reducer added, removed or changed",
        "courte": "The way this key is merged changes for threads that have already started.",
        "longue": "The reducer (`Annotated[list, operator.add]`, `add_messages`…) decides how an update "
        "combines with the existing value. Changing it during a thread's life can duplicate, overwrite or "
        "lose values already accumulated (message history, log).",
        "correction": "Introduce a new key with the new reducer and migrate, rather than changing the reducer "
        "in place.",
        "pour_po": "The history of conversations in progress may be duplicated or lost.",
    },
    "LGA105": {
        "titre": "Edge removed to a node that interrupts",
        "courte": "A path to a human approval step is gone.",
        "longue": "Removing an edge that led to a node containing an interrupt changes the route of paused "
        "threads and can bypass a human approval. It is not always a mistake, but it needs checking.",
        "correction": "Check that human approval is still on every path that needs it.",
        "pour_po": "Some requests may no longer go through a human approval step.",
    },
    "LGA106": {
        "titre": "Running threads on a node this version does not have",
        "courte": "The checkpointer holds threads that are waiting on this node right now.",
        "longue": "This rule only applies when `lgpact diff --threads` is given the checkpointer database. "
        "LGA101 says a change can lose threads; this one counts them. With LangGraph 1.3.3, a thread resumed "
        "when its node no longer exists ends with no error and without running the step. It is not deleted: "
        "its checkpoint stays in the database, and it runs again if a node with that name comes back and the "
        "human answer is given again. One exception: for a node inside a subgraph, the calling graph carries on "
        "without it and the step is lost for good. So the rule also warns about threads waiting on a node missing from both "
        "versions: an earlier deployment already left them stuck. A waiver on LGA101 does not cover LGA106. "
        "Only counts per node are read, never the content of conversations (ADR 0005).",
        "correction": "Keep the old node until these threads are done (`lgpact migrate --base REF` writes the "
        "snippet), or wait until they are before deploying.",
        "pour_po": "Requests in progress, counted in the database, will be stuck if this version is released.",
    },
    # ------------------------------------------------------------------ replay
    "LGA201": {
        "titre": "Side effect before interrupt()",
        "courte": "On resume, the node restarts from the top: this side effect will run again.",
        "longue": "When a human answers `interrupt()`, LangGraph re-runs the node from its first line. "
        "Everything placed before the interrupt is replayed: a payment, a message, a write or a billed "
        "request happens twice (reproduced double payment, langgraph issue #9185; long tool calls "
        "replayed, #7417). A LangGraph `@task` function is not replayed: its result is saved and read back on "
        "resume (checked with LangGraph 1.3.3), unless the interrupt is inside the task itself or `.func` is "
        "called directly. A call whose name suggests an effect is not reported when the whole function body "
        "was read and only computes a value. A name that is too common (`create`, `post`, `commit`) counts "
        "when the receiver comes from an HTTP client, a SQL database or a known service (Stripe, Twilio, "
        "Slack, AWS, GitHub, Jira, Notion). A tool that interrupts by itself is checked too: `ToolNode` "
        "restarts it from the top. A Stripe call with an `idempotency_key` that the resume computes again "
        "unchanged is not reported; Stripe may forget a key once it is 24 hours old: after that, the "
        "replayed call can pay again.",
        "correction": "Move the side effect after `interrupt()`, or into a separate node placed after the "
        "approval node, or put it in a `@task` function (`from langgraph.func import task`), or make it "
        "idempotent with a key stored in the state.",
        "pour_po": "A real action (payment, message, billed request) can run twice when a human approves.",
    },
    "LGA202": {
        "titre": "Interrupt without a checkpointer",
        "courte": "`interrupt()` or `interrupt_before/after` cannot work without a checkpointer.",
        "longue": "To pause a thread, LangGraph must save its state. Without a `checkpointer` at `compile`, "
        "the interrupt raises an error at run time, or the human approval can never resume. Subgraphs "
        "inherit the parent's checkpointer, and LangGraph Platform provides one: these cases are not "
        "reported. A checkpointer set after `compile()` (`agent.checkpointer = saver`) or passed through "
        "`compile(**options)` counts too: when lgpact cannot identify it, it says so with LGA003. A "
        "prebuilt agent that asks for approval (`HumanInTheLoopMiddleware`, `interrupt_on`, a tool that "
        "calls `interrupt()`) follows the same rule: the pause happens, then the resume fails (“Cannot use "
        "Command(resume=...) without checkpointer”, langchain 1.7.0). A subagent run inside a tool or a "
        "node inherits the checkpointer of the agent that calls it: it is not reported.",
        "correction": "Pass a checkpointer to `compile(checkpointer=...)` or "
        "`create_agent(checkpointer=...)` (PostgresSaver in production, InMemorySaver in tests).",
        "pour_po": "The human approval step planned in the flow cannot work as it stands.",
    },
    "LGA203": {
        "titre": "Side effect without an idempotency key",
        "courte": "If the node is replayed (resume, retry), the effect happens again.",
        "longue": "A node can run more than once: resume after an error, retry policy, replay after an "
        "interrupt. A side effect with no idempotency key can then happen several times. The key only "
        "counts if it reaches the effect's call: a positional or keyword argument whose name or value is a "
        "key (`idempotency_key=`, `job_id=idempotency_key`, `request_id`…), directly or through a "
        "variable derived from one. A key that is `None` or an empty string, or an `idempotency_key` "
        "variable computed but never passed to the call, protects nothing: the finding says so. An "
        "upsert, an `ON CONFLICT` or a `MERGE` written in a query or a call name counts instead, and so "
        "does an “already done” check in a condition; a comment or a docstring does not. A node with "
        "several effects without a key gets one finding per distinct call. With a contract, "
        "`idempotent = false` on a declared effect expects this key, and `idempotent = true` clears the "
        "finding; for an effect declared by `outil`, the key is looked for in the calls inside the tool's "
        "body.",
        "correction": "Compute an idempotency key (for example from the thread_id and the step) and pass it to "
        "the called service, in the call itself, or check in the state that the action has not already "
        "happened.",
        "pour_po": "After a technical incident, a real action can be repeated.",
    },
    "LGA204": {
        "titre": "Sensitive side effect without human approval",
        "courte": "A query execution, a message or a write happens with no human approval upstream.",
        "longue": "For an agent that runs queries, sends messages or writes data, a human approval before "
        "the action is the simplest guard against a model error. lgpact looks for a node containing "
        "`interrupt()`, or an `interrupt_before`, on every path that leads to the node. With a contract, "
        "`approbation = true` on a declared effect requires this approval: a single path that reaches the "
        "effect without going through the interrupt (an edge that skips the approval node) makes the "
        "finding blocking, and the message spells out that path. `approbation = false` clears the "
        "finding. An effect declared by `outil` (or an `appel` written inside a tool's body) is traced to "
        "the calls that run the tool (`tools_by_name[name]`, `tool.invoke`, `ToolNode`): when the node "
        'filters by name (`if tool_call["name"] in hitl_tools`), the tool must reach its call after an '
        "`interrupt()` in the same pass, or after an approval node upstream. Whatever cannot be decided "
        "comes out as LGA003 “tool not verified”. In a prebuilt agent, the approval is the `interrupt_on` "
        "entry that carries the tool's name; a tool with a sensitive effect and no such entry is reported.",
        "correction": "Add an approval node with `interrupt()` before the action, at least when it is costly "
        "or sensitive, and remove any edge that reaches the action without going through it.",
        "pour_po": "The agent triggers a real action that no human can approve first.",
    },
    "LGA205": {
        "titre": "Human approval set on a tool the agent does not have",
        "courte": "`interrupt_on` names an unknown tool: the approval never fires.",
        "longue": "`HumanInTheLoopMiddleware(interrupt_on={...})` and `create_deep_agent(interrupt_on={...})` "
        "tie an approval to a tool name. When no tool has that name, LangChain raises no error: the pause "
        "does not happen and the tool runs (checked with langchain 1.7.0 and deepagents 0.7.53). Two common "
        "causes: a typo (`sendEmail` for `send_email`), or the Python function's name when the decorator "
        'gives it another one (`@tool("send")`). The finding blocks when the name written looks like one of '
        "the agent's tools that runs without approval. Otherwise it is a warning: an entry left behind "
        "after a tool was removed is harmless. The rule stays silent when the tool list could not be read "
        "in full, and when the name belongs to a tool of another agent in the project (a shared "
        "dictionary).",
        "correction": "Write the tool's exact name in `interrupt_on`, as the model calls it (`tool.name`), "
        "or remove the entry if the tool no longer exists.",
        "pour_po": "An action the team believes needs approval goes out without anyone approving it.",
    },
    # ------------------------------------------------------------------ personal data
    "LGA301": {
        "titre": "Personal data persisted without purge",
        "courte": "This state key holds personal data and the checkpointer keeps it with no time limit.",
        "longue": "Each checkpoint is a full copy of the state. A key such as `salary`, `email` or "
        "`birth_date` is therefore stored at every step of every conversation, with no purge policy "
        "detected (TTL, thread deletion, retention). The GDPR requires a limited and justified retention "
        "period. Without a contract, the key is recognized by its name; when the contract declares "
        "`donnees.cles_personnelles`, those keys, and only those, are in scope.",
        "correction": "Keep only identifiers or aggregates in the state, and configure a purge (checkpointer "
        "TTL, deletion of finished threads, `delete_thread`).",
        "pour_po": "Personal data is kept in conversation backups with no time limit (GDPR).",
    },
    "LGA302": {
        "titre": "Persistent checkpointer without retention",
        "courte": "Checkpoints are stored durably with no purge policy detected.",
        "longue": "A Postgres, file-based SQLite or Redis checkpointer keeps every checkpoint of every thread, "
        "forever by default. Checkpoints contain the questions, the answers and the results. Without a TTL "
        "or a purge, the database grows and the data outlives any retention period. When the contract "
        "declares `duree_fil_jours`, retention must also be at least that long, wherever it can be read "
        "without running the code (`checkpointer.ttl.default_ttl` in langgraph.json, "
        "`donnees.retention_jours` in the contract): otherwise a paused thread is purged before it "
        "resumes. Without a contract, a hint written in the project is enough (`ttl`, `purge`, "
        "`retention`, `delete_thread`…). When the contract declares `donnees.retention_jours`, the "
        "promise is checked: only an observable purge counts, meaning the TTL in langgraph.json, a TTL "
        "passed to the checkpointer or written in a configuration file, or a purge call (`delete_thread`, "
        "`prune`, `DELETE FROM checkpoints`) at module level or in a function that the project calls or "
        "that a CI file, a Makefile or a script names. A purge function that nothing calls does not count, "
        "nor does a `RETENTION_DAYS` constant or a comment. A checkpointer received as a parameter is "
        "traced to where it is built (see LGA003).",
        "correction": "Configure retention: a checkpointer TTL (LangGraph Platform: `checkpointer.ttl` in "
        "langgraph.json), a scheduled job that deletes finished threads (`delete_thread`), or both.",
        "pour_po": "Conversations are saved with no planned deletion date (GDPR: retention period).",
    },
    "LGA303": {
        "titre": "Traces without masking",
        "courte": "Traces send the content of inputs and outputs unmasked.",
        "longue": "By default, LangSmith, Langfuse and OpenTelemetry record the full text of each step's "
        "inputs and outputs: questions, generated queries, results. For HR data, that is a transfer of "
        "personal data to a third-party tool. When the contract declares `traces_masquees = true`, this "
        "finding is blocking. Here lgpact checks that masking is configured, not that it covers "
        "everything: a trace's error field escapes input and output masking (LGA305).",
        "correction": "Turn on masking (`LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS`, an anonymizer, "
        "Langfuse `mask=`) or send only metadata. Masking inputs and outputs is not enough: the error "
        "field is not covered, and that is where the value passed to `interrupt()` ends up (LGA305). Write "
        "a test that intercepts the real upload and looks for a known piece of personal data in it.",
        "pour_po": "Monitoring tools receive the content of conversations, personal data included.",
    },
    "LGA304": {
        "titre": "Raw result in a log",
        "courte": "A log or a trace writes a raw result instead of a fingerprint.",
        "longue": "Writing the rows returned by a query to a log copies the data out of the system that "
        "protects it (access rights, masking). For traceability, a hash and a row count are enough to "
        "prove what was returned. Without a contract, a raw result is recognized by its name (`rows`, "
        "`results`…); when the contract declares `donnees.cles_personnelles`, those keys, and only those, "
        "are looked for in the logs. Inside a node function, a local variable derived from such a state "
        "key (assignment, call, f-string, subscript, unpacking) counts as the key itself. Evaluation "
        "environments (the suite declared in the contract, `evals/**/tasks/`, `evals/**/commun/`) hold "
        "synthetic data: they are excluded.",
        "correction": "Log the result's `hash` and `len` rather than its content.",
        "pour_po": "Technical logs contain data that should stay in the database.",
    },
    "LGA305": {
        "titre": "Personal data passed to interrupt() with tracing on",
        "courte": "The value passed to `interrupt()` goes into the traces' error field, outside masking.",
        "longue": "`interrupt(value)` pauses the thread by raising `GraphInterrupt`. The LangChain tracer "
        "records this exception as the node's error, as `repr(error)` followed by the stack trace: the "
        "trace's `error` field therefore contains `GraphInterrupt((Interrupt(value={...}),))`, with the "
        "whole value. `hide_inputs` and `hide_outputs` on the LangSmith client, like "
        "`LANGSMITH_HIDE_INPUTS` and `LANGSMITH_HIDE_OUTPUTS`, apply only to inputs and outputs: the "
        "error field goes out as is (reproduced by intercepting the upload, with langsmith 0.16.12, "
        "langchain-core 1.9.5 and langgraph 1.3.3). lgpact reports an `interrupt()` whose value refers to "
        "a personal key (a state key it reads, a dict key, an attribute, or the whole state) when tracing "
        "is on. Without a contract the key is recognized by its name; with `donnees.cles_personnelles`, "
        "those keys, and only those. A variable's name does not decide: inside the node function, a local "
        'variable derived from a personal state key (`text = format_contact(state["email"])`, through '
        "assignment, call, f-string, subscript or unpacking) carries that data, and the finding names the "
        "original key and the variable. Graphs in evaluation environments (the suite declared in the "
        "contract, `evals/**/tasks/`, `evals/**/commun/`) are excluded: their data is synthetic. When the "
        "contract declares `traces_masquees = true`, the finding is blocking. It is cleared when the "
        "project masks the error field: `anonymizer=` on the LangSmith client (also applied to the "
        "error), or a tracer that overrides `_get_stacktrace`. Anything passed through a fingerprint or a "
        "mask (`hash`, `len`, `mask`…) is not counted. For Langfuse and OpenTelemetry the mechanism has "
        "not been verified: the finding is raised as a precaution, and the test requested below settles "
        "it.",
        "correction": "Pass only an identifier to `interrupt()`, plus what the approver needs to read, with "
        "no personal data (the interface reads the rest from the state, through `get_state`), or mask the "
        "error field: `Client(anonymizer=...)` for LangSmith, or a tracer whose `_get_stacktrace` returns "
        "only the error type and the stack (an internal langchain-core method, to recheck on every "
        "upgrade). Either way, write a test that intercepts the real upload (the trace client's HTTP "
        "request), runs a thread through the interrupt and checks that no known personal data appears in "
        "what goes out.",
        "pour_po": "The approval request shown to a human is copied, in clear text, into the monitoring tool, "
        "even when masking is on.",
    },
    # ------------------------------------------------------------------ graph hygiene
    "LGA401": {
        "titre": "Cycle without a counter or guard",
        "courte": "A loop in the graph shows no counter and no numeric stop condition.",
        "longue": "A loop (self-correction, agent ↔ tools) that stops only when the model decides to can run "
        "until `recursion_limit`: cost, latency and a final error. lgpact looks for a numeric comparison "
        "in the cycle's routing functions or a counter in the state.",
        "correction": "Add a counter to the state (`attempts`) and a comparison in the routing function.",
        "pour_po": "One of the agent's loops has no clear limit: a risk of cost and slowness.",
    },
    "LGA402": {
        "titre": "Unreachable node",
        "courte": "No path leads from START to this node.",
        "longue": "A node that is declared but never reached is dead code, or the sign of a forgotten edge.",
        "correction": "Connect the node or delete it.",
        "pour_po": "A planned step of the agent never runs.",
    },
    "LGA403": {
        "titre": "Node with no path to END",
        "courte": "From this node, execution can never finish.",
        "longue": "If no path leads to END (or to a final node), a thread that goes through this node runs "
        "until `recursion_limit` and ends in an error.",
        "correction": "Add an outgoing edge to END or to a final node.",
        "pour_po": "Some requests can never complete.",
    },
    "LGA404": {
        "titre": "Conditional edge without path_map",
        "courte": "The destinations of this routing are invisible to the audit and to the diagram.",
        "longue": "Without `path_map` (or a `Literal[...]` annotation on the routing function), LangGraph "
        "cannot know where the edge may lead before it runs: the diagram is incomplete and path checks "
        "(reachability, upstream approval) become uncertain.",
        "correction": "Pass the list of destinations as the third argument of `add_conditional_edges`, or "
        'annotate the function with `-> Literal["a", "b"]`.',
        "pour_po": "Part of the agent's route is not visible on the diagram.",
    },
    "LGA405": {
        "titre": "Cyclic graph without recursion_limit",
        "courte": "The graph contains a loop and no explicit `recursion_limit` is configured.",
        "longue": "LangGraph's default limit applies silently. An explicit value, chosen for the use case, "
        "documents the agent's budget and avoids a late, costly error.",
        "correction": 'Pass `config={"recursion_limit": N}` when invoking, or use '
        "`.with_config(recursion_limit=N)`.",
        "pour_po": "Nobody chose the agent's loop limit explicitly.",
    },
    # ------------------------------------------------------------------ dependencies
    "LGA501": {
        "titre": "Vulnerable LangChain/LangGraph dependency",
        "courte": "A version of `langchain*` / `langgraph*` is affected by a known security advisory.",
        "longue": "lgpact runs `pip-audit` on the `langchain*`/`langgraph*` versions found in the lockfile or "
        "the dependency files. A critical advisory closes the gate. If `pip-audit` is not available or "
        "cannot reach its database, the finding is “not verified”: never a false green.",
        "correction": "Upgrade to a fixed version (the finding's `fix_versions`).",
        "pour_po": "A library the agent uses has a known security flaw.",
    },
    # ------------------------------------------------------------------ presence
    "LGA601": {
        "titre": "No eval set",
        "courte": "No eval set was found in the project.",
        "longue": "Without an eval set (reference questions and expected answers), a change of prompt, model "
        "or graph cannot be measured before release. lgpact looks for an `evals/` folder, `*eval*` files, "
        "or use of LangSmith `evaluate`, openevals, agentevals, deepeval or ragas.",
        "correction": "Create a small eval set (20 to 50 cases) and a command that runs it.",
        "pour_po": "Answer quality is not measured before each release.",
    },
    "LGA602": {
        "titre": "Evals missing from CI",
        "courte": "Evals exist but no CI runs them.",
        "longue": "Evals that only run by hand end up not running at all. lgpact looks for them in CI files "
        "(GitHub Actions, GitLab CI…) or in a `make` target that CI calls.",
        "correction": "Run the evals in CI, at least a fast, free version (mock model or cassette).",
        "pour_po": "Quality tests exist but do not automatically protect releases.",
    },
    "LGA603": {
        "titre": "No telemetry",
        "courte": "No tracing configuration (LangSmith, Langfuse, OpenTelemetry) was found.",
        "longue": "Without traces, a production incident cannot be reconstructed: which question, which "
        "path, what cost. Traces must be masked for personal data (see LGA303).",
        "correction": "Configure LangSmith, Langfuse or an OpenTelemetry export, with masking.",
        "pour_po": "If something goes wrong, it will be hard to understand what the agent did.",
    },
    "LGA604": {
        "titre": "Hard-coded model",
        "courte": "A provider's model class is instantiated directly in the code.",
        "longue": "Instantiating `ChatOpenAI(...)`, `ChatAnthropic(...)`… ties the code to one provider: "
        "switching models (cost, data sovereignty, a provider being banned) requires a code change. "
        '`init_chat_model("provider:model")` read from configuration, or an injected model, avoids this.',
        "correction": "Use `init_chat_model` with a model name taken from configuration, or inject the model.",
        "pour_po": "Switching model provider requires changing the code.",
    },
    "LGA605": {
        "titre": "Contract effect without an eval",
        "courte": "A risky effect declared in the contract is covered by no eval task.",
        "longue": "The agent's evals are Harbor tasks stored in `evals/<suite>/tasks/<task>/`. Each task's "
        "`Task.md` names the effect it covers with the line `Contract effect: <call>` (or the French "
        "`Effet du contrat : <call>`; separate several calls with commas). For each `[[contrat.effets]]` declared "
        "`approbation = true` or `idempotent = false`, lgpact looks for at least one `Task.md` that names "
        "it, by the end of the dotted name as written in the code, or by the tool name for an effect "
        "declared by `outil`. It searches `[contrat.evaluation] suite` if declared, otherwise every "
        "`evals/*/tasks/*/Task.md` in the project. The rule checks that the task exists and says what it "
        "covers; it does not run the task or read its verifier. Without a contract, it produces nothing.",
        "correction": "Write a task for this effect (at least “approved, runs exactly once” and “rejected, "
        "never runs”) and add the line `Contract effect: <call>` to its `Task.md`.",
        "pour_po": "A risky action of the agent is not checked by any end-to-end test scenario.",
    },
    # ------------------------------------------------------------------ contract
    "LGA701": {
        "titre": "Side effect not declared in the contract",
        "courte": "The code performs an action that the agent's contract does not mention.",
        "longue": "The contract (`[contrat]` in lgpact.toml) lists the side effects the agent is allowed to "
        "produce. Here lgpact recognizes, by its name, a call that runs a query, sends, pays or writes, "
        "and no `[[contrat.effets]]` entry matches it. Either the contract lags behind the code, or the "
        "agent does something the team never decided. Without a contract, this rule produces nothing.",
        "correction": 'Add a `[[contrat.effets]]` entry with `appel = "…"` (the end of the dotted name) and '
        "say whether it needs an approval and an idempotency key, or remove the call from the code.",
        "pour_po": "The agent performs a real action that is not on the list the team approved.",
    },
    "LGA702": {
        "titre": "Declared effect not found in the code",
        "courte": "The contract declares a side effect that no call in the code produces: it is stale.",
        "longue": "A declared effect is matched in the code by the end of its dotted name (`client.query` "
        "matches `self.client.query`). If no call matches, the call was renamed or removed, or the "
        "contract has a typo. In all three cases, the checks attached to this effect (approval, "
        "idempotency, replay) no longer apply to anything. An effect declared by `outil` is matched by "
        "the tool's name: a `@tool` function or class, a `StructuredTool`, or failing that the name "
        "written plainly in the code.",
        "correction": "Fix `appel` (or `outil`) so it matches the name written in the code, or remove the "
        "entry from the contract.",
        "pour_po": "The agent's list of allowed actions no longer matches what it does.",
    },
}
