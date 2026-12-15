"""What happens to a thread paused on interrupt() when the next deploy changes the graph.

Run: uv run --with "langgraph==1.3.3" python demo/paused_threads.py

A thread pauses on the node `review` for human approval. A new version of the graph is
deployed, then the human answers. Each scenario prints what the resumed thread returns.
"""

from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

emails_sent = []


class State(TypedDict):
    request: str
    note: str


class StateWithoutNote(TypedDict):
    request: str


def prepare(state):
    return {"note": "drafted"}


def review(state):
    emails_sent.append(state["request"])  # a side effect placed before interrupt()
    answer = interrupt("Approve?")
    return {"request": f"{state['request']} -> {answer}"}


def build(state_type, review_name, alias=None):
    graph = StateGraph(state_type)
    graph.add_node("prepare", prepare)
    graph.add_node(review_name, review)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", review_name)
    graph.add_edge(review_name, END)
    if alias:  # what `lgpact migrate` proposes: keep the old name for paused threads
        graph.add_node(alias, review)
        graph.add_edge(alias, END)
    return graph


def scenario(label, new_graph):
    checkpointer, config = InMemorySaver(), {"configurable": {"thread_id": "t1"}}
    emails_sent.clear()
    build(State, "review").compile(checkpointer=checkpointer).invoke({"request": "refund #42"}, config)
    resumed = new_graph.compile(checkpointer=checkpointer)
    result = resumed.invoke(Command(resume="approved"), config)
    approved = "approved" if "approved" in result["request"] else "LOST"
    print(f"{label:<40} answer={approved:<9} emails_sent={len(emails_sent)}")


scenario("same graph", build(State, "review"))
scenario("node renamed review -> approve", build(State, "approve"))
scenario("renamed + old name kept (lgpact migrate)", build(State, "approve", alias="review"))
scenario("state key 'note' removed", build(StateWithoutNote, "review"))
