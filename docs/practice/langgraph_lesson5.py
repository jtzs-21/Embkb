from langgraph.graph import StateGraph, START, END, MessagesState
from langchain_core.messages import HumanMessage, AIMessage


def node_add_user(state: MessagesState) -> dict:
    """节点①：加一条用户消息。"""
    return {"messages": [HumanMessage(content="你好")]}


def node_ai_reply(state: MessagesState) -> dict:
    """节点②：加一条 AI 回复。"""
    return {"messages": [AIMessage(content="你好！有什么可以帮你？")]}


class MsgState(MessagesState):
    node_msg_count: int  # 当前节点消息数（从 0 开始）


def node_count(state: MsgState) -> dict:
    """节点③：统计消息数。"""
    return {"node_msg_count": len(state["messages"])}

graph = StateGraph(MsgState)
graph.add_node("user", node_add_user)
graph.add_node("ai", node_ai_reply)
graph.add_node("count",node_count)
graph.add_edge(START, "user")
graph.add_edge("user", "ai")
graph.add_edge("ai", "count")
graph.add_edge("count", END)

app = graph.compile()
result = app.invoke({"messages": [HumanMessage(content="开始")]})

for m in result["messages"]:
    print(m.type, ":", m.content)

print("当前节点消息数：", result["node_msg_count"])
