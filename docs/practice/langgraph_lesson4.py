from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class LoopState(TypedDict):
    count: int      # 当前计数（从 0 开始）
    target: int     # 目标值
    max_count:int   # 最大计数（防止死循环，超过就强制结束）


def node_increment(state: LoopState) -> dict:
    """节点①：count 加 1。"""
    return {"count": state["count"] + 1}


def route_to_end_or_loop(state: LoopState) -> str:
    """【条件边函数】够了吗？够 → end，不够 → 回去继续加。"""
    if state["count"] >= state["target"] or state["count"] > state["max_count"]:
        return "end"
    return "loop"


graph = StateGraph(LoopState)
graph.add_node("increment", node_increment)
graph.add_edge(START, "increment")

graph.add_conditional_edges(
    "increment",
    route_to_end_or_loop,
    {"end": END, "loop": "increment"},   # ← 关键：loop 指向它自己！
)

app = graph.compile()
print(app.invoke({"count": 0, "target": 5, "max_count":10})) 
print(app.invoke({"count": 0, "target": 6, "max_count":4})) 
