"""LangGraph 硬约束 Agent：先查知识库，没查到才联网。

和「提示词引导」（软约束，模型可能不遵守）不同：
这里用图结构把「先内网后外网」写死——
retrieve_kb 是必经节点，search_web 只有知识库没结果才会走到。

流程：
  START → retrieve_kb
            ├─ 查到 → generate（不联网，直接回答）
            └─ 没查到 → search_web → generate（联网后回答）
"""

from typing import TypedDict

from langchain_community.tools import TavilySearchResults
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from embkb.retrieval import vectorstore
from embkb.llm.client import chat_model

# 知识库没查到时的特殊标记（用于条件分支判断）
NO_RESULTS = "__NO_RESULTS__"

# 相关性阈值：「检索到了」≠「有答案」。
# 向量检索永远返回 top-k，哪怕都不相关；低于此阈值视为「知识库没查到」，走联网。
RELEVANCE_THRESHOLD = 0.5

SYSTEM_PROMPT = (
    "你是智能助理，根据提供的资料回答用户问题。"
    "如果资料不足，如实说明。回答用中文，简洁准确。"
)


class AgentState(TypedDict):
    question: str
    kb_results: str
    web_results: str
    answer: str


async def retrieve_kb(state: AgentState) -> dict:
    """节点①：查知识库（必经节点，图结构保证一定先执行）。

    注意：检索到 top-k 不代表真的有答案——向量检索永远返回结果，
    所以用相关性阈值判断「真查到了 vs 没查到」。
    """
    hits = vectorstore.search_hybrid(state["question"], top_k=3)
    if not hits or hits[0]["rerank_score"] < RELEVANCE_THRESHOLD:
        return {"kb_results": NO_RESULTS}
    text = "\n\n".join(f"[{i + 1}] {h['text']}" for i, h in enumerate(hits))
    return {"kb_results": text}


def should_search_web(state: AgentState) -> str:
    """条件边：知识库没结果 → 联网；有结果 → 直接生成。"""
    if "联网" in state["question"]:
        return "search_web"
    return "search_web" if state["kb_results"] == NO_RESULTS else "generate"


async def search_web(state: AgentState) -> dict:
    """节点②：联网搜索（只有知识库没查到才走到这里）。"""
    print("走了 search_web")
    tool = TavilySearchResults(max_results=3)
    results = tool.invoke(state["question"])
    return {"web_results": str(results)}


async def generate(state: AgentState) -> dict:
    """节点③：根据检索到的资料生成最终回答。"""
    print("走了 generate")
    context_parts = []
    if state["kb_results"] != NO_RESULTS:
        context_parts.append(f"【知识库资料】\n{state['kb_results']}")
    if state.get("web_results"):
        context_parts.append(f"【联网搜索资料】\n{state['web_results']}")
    context = "\n\n".join(context_parts) or "（没有任何检索到资料）"

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=f"资料：\n{context}\n\n问题：{state['question']}"),
    ]
    response = await chat_model.ainvoke(messages)
    return {"answer": response.content}


def build_kb_first_agent():
    """构建「先知识库、后联网」的 LangGraph 条件分支 Agent。"""
    graph = StateGraph(AgentState)

    graph.add_node("retrieve_kb", retrieve_kb)
    graph.add_node("search_web", search_web)
    graph.add_node("generate", generate)

    graph.add_edge(START, "retrieve_kb")
    graph.add_conditional_edges(
        "retrieve_kb",
        should_search_web,
        {"search_web": "search_web", "generate": "generate"},
    )
    graph.add_edge("search_web", "generate")
    graph.add_edge("generate", END)

    return graph.compile(checkpointer=InMemorySaver())


# 模块级单例
kb_first_agent = build_kb_first_agent()

import asyncio

async def main():
    await kb_first_agent.ainvoke(
        {"question": "彭康跃的PID经验怎么样？"},
        config={"configurable": {"thread_id": "t1"}},
    )
    await kb_first_agent.ainvoke(
        {"question": "请联网搜索最新的AI新闻"},
        config={"configurable": {"thread_id": "t2"}},
    )

asyncio.run(main())

