from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class GradeState(TypedDict):
    score: float    # 输入分数
    verdict: str    # 判分结果（黑板里写这个）


def node_grade(state: GradeState) -> dict:
    """节点①：判分，把结果写进黑板。"""
    s = state["score"]
    if s >= 95:
        v = "perfect"
    elif s >= 90:
        v = "excellent"
    elif s >= 60:
        v = "pass"
    else:
        v = "fail"
    return {"verdict": v}


def node_perfect(state: GradeState) -> dict:
    """节点②：学霸的分支。"""
    return {"verdict": state["verdict"] + " -> 完美"}


def node_excellent(state: GradeState) -> dict:
    """节点②：优秀的分支。"""
    return {"verdict": state["verdict"] + " -> 太棒了"}


def node_pass(state: GradeState) -> dict:
    """节点③：及格的分支。"""
    return {"verdict": state["verdict"] + " -> 刚及格"}


def node_fail(state: GradeState) -> dict:
    """节点④：不及格的分支。"""
    return {"verdict": state["verdict"] + " -> 需补考"}


def route_by_verdict(state: GradeState) -> str:
    """【条件边函数】读黑板，返回一个 key。"""
    return state["verdict"]     # 返回 "excellent" / "pass" / "fail"


graph = StateGraph(GradeState)
graph.add_node("perfect", node_perfect)
graph.add_node("grade", node_grade)
graph.add_node("excellent", node_excellent)
graph.add_node("pass", node_pass)
graph.add_node("fail", node_fail)

graph.add_edge(START, "grade")                     # 先进判分节点

graph.add_conditional_edges(
    "grade",                                       # ① 源节点
    route_by_verdict,                              # ② 路由函数
    {
        "perfect": "perfect",                     # ③ 路径映射表
        "excellent": "excellent",                   
        "pass": "pass",
        "fail": "fail"
    },
)

graph.add_edge("perfect", END)                   
graph.add_edge("excellent", END)                   # 三个分支各自结束
graph.add_edge("pass", END)
graph.add_edge("fail", END)

app = graph.compile()
print(app.invoke({"score": 85}))     # 应走 pass 分支
print(app.invoke({"score": 40}))     # 应走 fail 分支
print(app.invoke({"score": 96}))
