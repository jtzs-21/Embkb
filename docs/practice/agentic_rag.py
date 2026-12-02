import asyncio
from typing import TypedDict

from langchain_community.tools import TavilySearchResults
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import StateGraph, START, END

from embkb.retrieval import vectorstore
from embkb.llm.client import chat_model

#运行：.venv\Scripts\python.exe -m LangGraph.agentic_rag

NO_RESULTS = "__NO_RESULTS__"
MAX_RETRIES = 2   # 最多重查 2 次
RELEVANCE_THRESHOLD = 0.5


#TypedDict 里声明了字段 ≠ 运行时一定有值。 只要有一条路径可能跳过写它的节点，读它就要用 .get()。
class AgenticState(TypedDict):
    question: str
    kb_results: str
    web_results: str
    retries: int
    answer: str


async def retrieve_kb(state: AgenticState) -> dict:
    """节点①：查知识库（用当前 state 里的 question 查）。"""
    print("检索了")
    hits = vectorstore.search_hybrid(state["question"], top_k=3)
    if not hits or hits[0]["rerank_score"] < RELEVANCE_THRESHOLD:
        return {"kb_results": NO_RESULTS}
    text = "\n\n".join(f"[{i + 1}] {h['text']}" for i, h in enumerate(hits))
    return {"kb_results": text}


def should_retry(state: AgenticState) -> str:
    """条件边：有结果→generate；没结果→看重试次数。"""
    if state["kb_results"] != NO_RESULTS:
        return "generate"
    if state["retries"] < MAX_RETRIES:
        return "rewrite"
    return "search_web"


#route_question 让"你好"这条路径跳过了 retrieve_kb：
#"你好" → route_question → 直接 generate（没经过 retrieve_kb！）
#而 generate 第 82 行 state["kb_results"] —— kb_results 这个字段从来没被写过（retrieve_kb 没跑，没人填它）。TypedDict 只是声明"可能有这个键"，不是"一定有"。读一个不存在的键 → KeyError。
def route_question(state: AgenticState) -> str:
    """条件边：简单寒暄直接答，否则检索。"""
    q = state["question"].strip()
    simple_keywords = ["你好", "谢谢", "你是谁", "再见", "在吗"]
    if any(k in q for k in simple_keywords):
        return "generate"       # 不检索，直接生成
    return "retrieve"           # 走检索


async def rewrite_query(state: AgenticState) -> dict:
    """节点②：让模型带着上一轮结果改写查询，重试次数 +1。

    关键：读 state 里的 question 和 kb_results（上一轮结果），
    让模型知道"上次这么问没查到"，从而换个角度重新问。
    """
    prompt = (
        "你是查询改写助手。上一轮用以下问题检索知识库，没有查到足够信息。\n"
        f"原问题：{state['question']}\n"
        f"上一轮结果：{state['kb_results']}\n\n"
        "请把问题改写成更可能命中知识库的新查询（提取关键词、换表述）。只输出新查询，不要其他内容。"
    )
    resp = await chat_model.ainvoke([HumanMessage(content=prompt)])
    return {
        "question": resp.content.strip(),
        "retries": state["retries"] + 1,
    }


async def search_web(state: AgenticState) -> dict:
    """节点③：重试用尽，转联网。"""
    tool = TavilySearchResults(max_results=3)
    results = tool.invoke(state["question"])
    return {"web_results": str(results)}


async def generate(state: AgenticState) -> dict:
    """节点④：根据最终检索结果生成回答。"""
    context_parts = []
    #if state.get("kb_results") != NO_RESULTS:          # ① 条件用了 .get()（安全）
    #context_parts.append(f"【知识库资料】\n{state['kb_results']}")   # ② 但这里还是 state['...']！
    #.get() 只保护"你写 .get() 的那一次访问"。当 kb_results 不存在时，① 不报错，但 ② 照样 KeyError。
    #state.get("kb_results") 在键不存在时返回 None，而：
    #None != NO_RESULTS  →  True
    #None 不等于 "__NO_RESULTS__"，所以条件成立 → 走进 if 体 → 然后 ② state['kb_results'] 崩了。
    #换句话说：你的条件把"没查到"当成了"查到了"，还用了不安全的方式去取值。
    kb = state.get("kb_results")
    if kb and kb != NO_RESULTS:
        context_parts.append(f"【知识库资料】\n{kb}")
    if state.get("web_results"):
        context_parts.append(f"【联网搜索资料】\n{state['web_results']}")
    context = "\n\n".join(context_parts) or "（没有任何检索到资料）"

    resp = await chat_model.ainvoke([
        SystemMessage(content="你是知识库问答助手，根据资料回答问题，资料不足要说明。"),
        HumanMessage(content=f"资料：{context}\n问题：{state['question']}"),
    ])
    return {"answer": resp.content}


graph = StateGraph(AgenticState)
graph.add_node("retrieve_kb", retrieve_kb)
graph.add_node("rewrite_query", rewrite_query)
graph.add_node("search_web", search_web)
graph.add_node("generate", generate)

graph.add_conditional_edges(
    START,
    route_question,
    {"retrieve": "retrieve_kb", "generate": "generate"},
)
graph.add_conditional_edges(
    "retrieve_kb",
    should_retry,
    {"generate": "generate", "rewrite": "rewrite_query", "search_web": "search_web"},
)
graph.add_edge("rewrite_query", "retrieve_kb")   # ← 循环回到自己
graph.add_edge("search_web", "generate")
graph.add_edge("generate", END)

app = graph.compile()

async def main():
    result = await app.ainvoke({"question": "你好", "retries": 0})
    print("重试次数:", result["retries"])
    print("回答:", result["answer"])

asyncio.run(main())
