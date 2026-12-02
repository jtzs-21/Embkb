from typing import TypedDict  #导入 TypedDict——一个用来**定义"字典的结构"**的工具
from langgraph.graph import StateGraph, START, END              # ②
#StateGraph：图的构造函数。它是 LangGraph 的核心类，负责把节点和边组装成一张图。
#START：一个特殊节点常量，代表"图的入口"。它不是真实函数，只是流程起点。
#END：特殊节点常量，代表"图的出口"。运行到 END 就结束。


class DemoState(TypedDict):                                     # ③
    text: str      # 输入的文字
    upper: str     # 大写后的结果
    length: int    # 长度
    length_2: int


def node_to_upper(state: DemoState) -> dict:                    # ④
    return {"upper": state["text"].upper()}


def node_measure(state: DemoState) -> dict:                     # ⑤
    return {"length": len(state["upper"])}


def node_double(state: DemoState) -> dict:
    return {"length_2": state["length"] * 2}


graph = StateGraph(DemoState)                                   # ⑥
graph.add_node("to_upper", node_to_upper)                       # ⑦
graph.add_node("measure", node_measure)
graph.add_node("double", node_double)
graph.add_edge(START, "to_upper")                               # ⑧
graph.add_edge("to_upper", "measure")
graph.add_edge("measure", "double")
graph.add_edge("double", END)

app = graph.compile()                                           # ⑨
result = app.invoke({"text": "hello langgraph"})                # ⑩
print(result)
