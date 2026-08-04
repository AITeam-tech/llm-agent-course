from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, RemoveMessage, SystemMessage
from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver
from langgraph.graph import END, START, MessagesState, StateGraph

from .compression import SUMMARY_KEEP_MESSAGES, SUMMARY_TRIGGER_MESSAGES
from .core import Message
from .llm import QwenClient


SUMMARY_SOURCE = "summarization"


def _as_message_dict(message: BaseMessage) -> Message:
    role = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
    }.get(message.type, "system")
    return {"role": role, "content": str(message.content)}


def run_checkpoint_conversation(
    llm: QwenClient,
    mysql_url: str,
    *,
    user_id: str,
    session_id: str,
    message: str,
) -> dict[str, Any]:
    """只用 MessagesState 保存会话，并在消息达到阈值时生成滚动摘要。"""

    builder = StateGraph(MessagesState)

    def summarize_history(state: MessagesState) -> dict[str, list[BaseMessage]]:
        messages = list(state["messages"])
        summary_messages = [
            item
            for item in messages
            if item.additional_kwargs.get("lc_source") == SUMMARY_SOURCE
        ]
        conversation = [item for item in messages if item not in summary_messages]
        if len(conversation) < SUMMARY_TRIGGER_MESSAGES:
            return {}

        older = conversation[:-SUMMARY_KEEP_MESSAGES]
        previous_summary = (
            str(summary_messages[-1].content) if summary_messages else None
        )
        summary = llm.summarize(
            [_as_message_dict(item) for item in older],
            previous_summary,
        )
        removals = [
            RemoveMessage(id=item.id)
            for item in [*summary_messages, *older]
            if item.id is not None
        ]
        return {
            "messages": [
                *removals,
                SystemMessage(
                    content=summary,
                    additional_kwargs={"lc_source": SUMMARY_SOURCE},
                ),
            ]
        }

    def call_model(state: MessagesState) -> dict[str, list[AIMessage]]:
        messages = list(state["messages"])
        summaries = [
            item
            for item in messages
            if item.additional_kwargs.get("lc_source") == SUMMARY_SOURCE
        ]
        conversation = [item for item in messages if item not in summaries]
        model_messages = [
            *[_as_message_dict(item) for item in summaries],
            *[_as_message_dict(item) for item in conversation],
        ]
        return {"messages": [AIMessage(content=llm.reply(model_messages))]}

    builder.add_node("summarize_history", summarize_history)
    builder.add_node("call_model", call_model)
    builder.add_edge(START, "summarize_history")
    builder.add_edge("summarize_history", "call_model")
    builder.add_edge("call_model", END)

    config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}
    with PyMySQLSaver.from_conn_string(mysql_url) as checkpointer:
        checkpointer.setup()
        graph = builder.compile(checkpointer=checkpointer)
        result = graph.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config=config,
        )

    messages = list(result["messages"])
    answer = str(messages[-1].content)
    return {
        "answer": answer,
        "messages": [_as_message_dict(item) for item in messages],
    }
