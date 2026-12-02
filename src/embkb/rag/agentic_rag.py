"""以证据质量驱动的有限次检索、联网与流式生成。"""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_tavily import TavilySearch
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from embkb.core import steps as S
from embkb.core.memory import render_history
from embkb.core.text import is_smalltalk
from embkb.core.telemetry import record
from embkb.llm.client import chat_model, grader_model, invoke_model, stream_tokens
from embkb.rag.evidence import pack_evidence
from embkb.rag.grading import (
    ANSWERABILITY_EVIDENCE_BUDGET, ANSWERABILITY_PER_DOC_BUDGET, ANSWER_SCOPE_RULE,
    REJECT_ANSWER, EvidenceGrade, grade_evidence, grade_to_trace, resolve_route,
)
from embkb.retrieval.pipeline import retrieve

MAX_RETRIES = 3
GENERATE_SYSTEM_PROMPT = (
    "你是知识库问答助手，只根据提供的资料回答问题。使用简体中文。"
    "每个关键结论标注资料中的引用编号，例如[1]。"
    "来源为网址的资料请注明来自联网搜索。资料没有覆盖的内容明确说明，不要编造。"
    "对话历史只用于理解用户问题，不作为事实依据。" + ANSWER_SCOPE_RULE
)


class AgenticState(TypedDict, total=False):
    question: str
    original_question: str
    query: str
    history: list
    options: dict
    top_k: int
    hits: list[dict]
    grade: dict
    fallback_hits: list[dict]
    fallback_grade: dict
    fallback_trace: dict
    retries: int
    queries: list[str]
    exhausted: bool
    web_used: bool
    answer: str
    verdict: str
    trace: dict
    allow_web: bool


async def retrieve_kb(state: AgenticState) -> dict:
    """检索当前查询并保留已尝试查询和阶段读数。"""
    writer = get_stream_writer()
    loop = asyncio.get_running_loop()
    active = True
    writer({"stage": "searching", "stats": {}})

    def relay(stage: str, stats: dict) -> None:
        if active:
            loop.call_soon_threadsafe(writer, {"stage": stage, "stats": stats})

    trace = dict(state.get("trace") or {})
    query = state.get("query") or state["question"]
    try:
        hits = await retrieve(
            query, state.get("top_k", 5), trace=trace, on_stage=relay,
            **(state.get("options") or {}),
        )
    finally:
        active = False
    pack = pack_evidence(hits)
    return {
        "hits": list(pack.documents), "trace": trace,
        "queries": [*state.get("queries", []), query],
    }


async def assess(state: AgenticState) -> dict:
    """在生成之前评估证据，并决定是否需要补检索。"""
    started = time.perf_counter()
    grade = await grade_evidence(
        state["question"], state.get("hits") or [],
        budget=ANSWERABILITY_EVIDENCE_BUDGET, per_doc_budget=ANSWERABILITY_PER_DOC_BUDGET,
    )
    trace = {**state.get("trace", {}), **grade_to_trace(grade)}
    trace["grading_elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    trace["evidence_grader_char_budget"] = ANSWERABILITY_EVIDENCE_BUDGET
    result = {"grade": grade.model_dump(), "trace": trace}
    if resolve_route(grade, bool(state.get("hits"))) == "answer":
        result.update(fallback_hits=state["hits"], fallback_grade=grade.model_dump(), fallback_trace=trace)
    return result


def route_question(state: AgenticState) -> str:
    """独立寒暄直接生成，其余问题检索。"""
    return "generate" if is_smalltalk(state["question"]) else "retrieve"


def should_retry(state: AgenticState) -> str:
    """充分证据直接生成，证据不足时有界改写或联网。"""
    grade = state.get("grade") or {}
    if grade.get("relevance") != "none" and grade.get("answerability") == "sufficient":
        return "generate"
    if state.get("retries", 0) < MAX_RETRIES and not state.get("exhausted"):
        return "rewrite"
    return "search_web" if state.get("allow_web",True) else "generate"


async def rewrite_query(state: AgenticState) -> dict:
    """保留原问题，改写检索查询并阻止相同查询循环。"""
    response = await invoke_model(grader_model, [HumanMessage(content=(
        "把原问题改写成更容易检索到答案的技术术语查询。不要回答，只输出查询。\n"
        f"原问题：{state['question']}\n"
        f"已尝试：{state.get('queries', [])}\n"
        f"证据缺口：{(state.get('grade') or {}).get('reason', '')}"
    ))])
    query = str(response.content).strip()
    exhausted = not query or query in state.get("queries", [])
    return {"query": query or state["question"], "exhausted": exhausted, "retries": state.get("retries", 0) + 1}


def after_rewrite(state: AgenticState) -> str:
    """重复改写直接联网，不再次请求同一个检索。"""
    if not state.get("exhausted"): return "retrieve_kb"
    return "search_web" if state.get("allow_web",True) else "generate"


def usable_local(state: AgenticState):
    fallback = (state.get("grade") or {}).get("relevance") == "none" and bool(state.get("fallback_hits"))
    grade = state.get("fallback_grade",{}) if fallback else state.get("grade",{})
    hits = state.get("fallback_hits",[]) if fallback else state.get("hits",[]) if grade.get("relevance") != "none" else []
    trace = dict(state.get("fallback_trace",{}) if fallback else state.get("trace",{}))
    if fallback: trace["evidence_fallback_applied"] = True
    return hits,grade,trace


async def search_web(state: AgenticState) -> dict:
    """把联网结果转为有界证据，失败时保留可用的本地资料。"""
    local,grade,trace = usable_local(state)
    try:
        record("web_requests")
        result = await TavilySearch(max_results=5).ainvoke({"query": state["question"]})
        rows = result.get("results", []) if isinstance(result, dict) else []
        web = [
            {"text": str(row.get("content") or ""), "source": str(row.get("url") or row.get("title") or "联网搜索"), "origin": "web"}
            for row in rows if row.get("content")
        ]
    except Exception as exc:
        web = []
        trace["web_error_code"] = type(exc).__name__
    # 联网合并后按最终证据顺序重新编号。
    pack = pack_evidence([{k: v for k, v in h.items() if k != "citation_id"} for h in [*local, *web]])
    return {"hits": list(pack.documents), "grade": grade, "web_used": any(h.get("origin") == "web" for h in pack.documents), "trace": trace}


async def generate(state: AgenticState) -> dict:
    """只在证据判定后流式生成，无法作答时直接发出固定拒答。"""
    writer = get_stream_writer()
    hits = state.get("hits") or []
    smalltalk = is_smalltalk(state["question"])
    grade = state.get("grade") or {}
    trace = dict(state.get("trace",{}))
    if not smalltalk and not state.get("web_used"):
        hits,grade,trace = usable_local(state)
    if not smalltalk and not state.get("web_used") and resolve_route(EvidenceGrade.model_validate(grade), bool(hits)) == "no_knowledge":
        return {"answer": REJECT_ANSWER, "hits": [], "verdict": "no_knowledge"}
    pack = pack_evidence(hits)
    trace.update(evidence_characters=pack.characters,evidence_omitted_count=pack.omitted_count)
    history = render_history(state.get("history") or [])
    messages = [
        SystemMessage(content=GENERATE_SYSTEM_PROMPT if not smalltalk else "你是知识库助手，请用一句简短友好的中文回应寒暄。"),
        HumanMessage(content=f"<对话历史>\n{history}\n</对话历史>\n<资料>\n{pack.text}\n</资料>\n<问题>\n{state.get('original_question') or state['question']}\n</问题>"),
    ]
    writer({"stage": "generating", "stats": {"evidence_count": len(pack.documents)}})
    started = time.perf_counter()
    parts = []
    async with aclosing(stream_tokens(chat_model, messages)) as tokens:
        async for token in tokens:
            parts.append(token)
            writer({"content": token})
    trace["generation_elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    return {"answer": "".join(parts), "hits": list(pack.documents), "trace": trace, "verdict": "answer"}


graph = StateGraph(AgenticState)
for name, node in [("retrieve_kb", retrieve_kb), ("assess", assess), ("rewrite_query", rewrite_query), ("search_web", search_web), ("generate", generate)]:
    graph.add_node(name, node)
graph.add_conditional_edges(START, route_question, {"retrieve": "retrieve_kb", "generate": "generate"})
graph.add_edge("retrieve_kb", "assess")
graph.add_conditional_edges("assess", should_retry, {"generate": "generate", "rewrite": "rewrite_query", "search_web": "search_web"})
graph.add_conditional_edges("rewrite_query", after_rewrite)
graph.add_edge("search_web", "generate")
graph.add_edge("generate", END)
agentic_rag_app = graph.compile()

_NODE_STEPS = {
    "retrieve_kb": (S.ICON_RECALL_DONE, "知识库检索完成"),
    "assess": (S.ICON_GRADE, "证据评估完成"),
    "rewrite_query": (S.ICON_REWRITE, "改写查询后重查"),
    "search_web": (S.ICON_WEB, "联网检索完成"),
}


async def ask_agentic_events(
    question: str, emitter: S.StepEmitter | None = None, *, top_k: int = 5,
    history: list | None = None, original_question: str | None = None, allow_web: bool = True, **options,
) -> AsyncIterator[dict]:
    """转发图的实时阶段与答案，收尾只返回与已发正文一致的结果。"""
    emitter = emitter or S.StepEmitter()
    state = {}
    emitted = False
    async with aclosing(agentic_rag_app.astream(
        {"question": question, "original_question": original_question or question, "query": question,
         "retries": 0, "queries": [], "hits": [], "trace": {}, "options": options,
         "top_k": top_k, "history": history or [],"allow_web":allow_web},
        stream_mode=["updates", "custom"],
        config={"recursion_limit": 32},
    )) as graph_events:
        async for mode, chunk in graph_events:
            if mode == "custom":
                if "content" in chunk:
                    emitted = True
                    yield {"content": chunk["content"]}
                else:
                    icon, label, detail = S.stage_frame(chunk["stage"], chunk.get("stats") or {})
                    yield emitter(icon, label, detail)
                continue
            for node, update in chunk.items():
                state.update(update or {})
                if node in _NODE_STEPS:
                    icon, label = _NODE_STEPS[node]
                    detail = (state.get("grade") or {}).get("reason", "") if node == "assess" else state.get("query", "") if node == "rewrite_query" else ""
                    yield emitter(icon, label, detail)
    answer = state.get("answer") or ""
    if answer and not emitted:
        yield {"content": answer}
    refused = state.get("verdict") == "no_knowledge"
    yield emitter(S.ICON_REFUSE if refused else S.ICON_ANSWER, "未找到可用证据" if refused else "回答完成", "")
    trace = {**state.get("trace", {}), "retrieval_attempts": len(state.get("queries", [])), "attempted_queries": state.get("queries", [])}
    yield {"result": {"answer": answer, "hits": state.get("hits", []), "trace": trace, "web_used": state.get("web_used", False), "verdict": state.get("verdict", "answer")}}
