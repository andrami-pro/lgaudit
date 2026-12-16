"""What happens when a human approval names a tool that the agent does not have.

Run: uv run --with "langchain==1.7.0" --with "langgraph==1.3.3" python demo/misspelled_approval.py

The model is a fake one that calls `send_email` once: no key, no network. Each scenario prints
whether the agent paused for approval and how many emails had already left at that point.
"""

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

emails_sent = []


class FakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@tool
def send_email(to: str) -> str:
    """Send an email."""
    emails_sent.append(to)
    return "sent"


def scenario(approved_tool):
    emails_sent.clear()
    call = {"name": "send_email", "args": {"to": "client"}, "id": "call-1"}
    agent = create_agent(
        FakeModel(messages=iter([AIMessage("", tool_calls=[call]), AIMessage("done")])),
        [send_email],
        middleware=[HumanInTheLoopMiddleware(interrupt_on={approved_tool: True})],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "t1"}}
    result = agent.invoke({"messages": [("user", "Write to the client")]}, config)
    paused = "yes" if "__interrupt__" in result else "NO"
    print(f"approval on {approved_tool:<12} paused={paused:<4} emails_sent={len(emails_sent)}")


scenario("send_email")
scenario("sendEmail")
