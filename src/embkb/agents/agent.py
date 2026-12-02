import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import aclosing
from contextvars import ContextVar

from langchain.agents import create_agent
from langchain_core.messages import AIMessageChunk, HumanMessage
from langchain_core.tools import tool
from langchain_tavily import TavilySearch
from langgraph.config import get_stream_writer

from embkb.core import steps as S
from embkb.retrieval import vectorstore
from embkb.llm.client import create_chat_model
from embkb.core.memory import trim_history
from embkb.rag.evidence import CitationRegistry
from embkb.llm.memory import memory, record_turn


_citations: ContextVar[CitationRegistry | None] = ContextVar("agent_citations", default=None)
_writer_loop: ContextVar[asyncio.AbstractEventLoop | None] = ContextVar("agent_writer_loop", default=None)


@tool
def search_knowledge_base(query: str) -> str:
    """在本地嵌入式技术知识库中检索相关内容。

    库里收的是嵌入式/物联网的技术资料：STM32F10x 参考手册与固件库手册、
    Cortex-M3 编程手册与权威指南、MPU-6050 数据手册、Modbus 协议规范，
    以及 FreeRTOS、CMake、Linux 等开发文档。这类问题先查这里。
    注意：不要用它搜索实时新闻或外部信息（那是 Tavily 的活）。
    返回检索到的最相关片段文本。
    """
    try:
        writer = get_stream_writer()
    except Exception:
        writer = None  # 没在图里跑（比如单测直接调这个函数），照常检索

    trace: dict = {}
    loop = _writer_loop.get()

    def send(event):
        if writer is not None:
            if loop is not None:
                loop.call_soon_threadsafe(writer, event)
            else:
                writer(event)

    def relay(step: str, payload: dict) -> None:
        if writer is not None:
            send({"stage": step, "stats": payload})

    hits = vectorstore.search_hybrid(query, top_k=3, trace=trace, on_stage=relay)
    registry = _citations.get() or CitationRegistry()
    pack = registry.pack(hits)
    hits = list(pack.documents)
    if not hits:
        return "知识库中没有找到相关内容，或本轮证据预算已用尽。"
    if writer is not None:
        send({"stage": "kb_hits", "hits": hits, "trace": trace})
    return pack.text


tavily_tool = TavilySearch(max_results=5)


SYSTEM_PROMPT = (
    "你是「我的AI助手」，一个有工具可用的智能助理，能查本地知识库和联网搜索。\n"
    "【职责】准确回答用户问题，优先用内部知识，再考虑外部信息。\n"
    "【工具使用策略】严格按以下顺序：\n"
    "1. 嵌入式/技术类问题（芯片、外设、通信协议、驱动、RTOS、构建工具等）\n"
    f"   → 一律先用 {search_knowledge_base.name} 查本地知识库，不要凭自己的记忆直接答。\n"
    "2. 知识库返回「没有找到相关内容」，或问题需要实时/外部信息（价格、供货、\n"
    f"   最新版本、新闻）→ 才用 {tavily_tool.name} 联网搜索。\n"
    "3. 问题含糊不清（如「对比两个方案」但没指明是哪两个）→ 先反问澄清，不要乱猜。\n"
    "【输出】使用简体中文，简洁回答用户实际提出的问题。\n"
    "知识库事实的每个关键结论必须带工具提供的方括号引用编号，例如[1]、[4]；"
    "沿用原编号，不重新编号，不能只写文件名来代替引用。联网资料标注实际来源链接。\n"
    "【边界】只根据工具资料作答，不从模型记忆补充额外协议、参数或背景知识。"
    "资料没有覆盖的部分明确说明；工具都无法回答时，诚实说明，绝不编造。"
)


def create_search_agent():
    """创建双工具 Agent（本地知识库 + Tavily 联网），create_agent 自动跑 ReAct 循环，system_prompt 规定先内后外的策略顺序。"""
    # 不用 checkpointer：历史显式拼进 messages，留 saver 会内存泄漏且与 memory 形成两套事实来源。
    return create_agent(
        model=create_chat_model(max_retries=2),
        tools=[search_knowledge_base, tavily_tool],
        system_prompt=SYSTEM_PROMPT,
    )


search_agent = create_search_agent()


_TOOL_LABELS = {
    search_knowledge_base.name: ("📚", "知识库检索"),
    tavily_tool.name: ("🌐", "联网搜索"),
}


def _tool_label(name: str) -> tuple[str, str]:
    return _TOOL_LABELS.get(name, (S.ICON_TOOL, name))


# 先缓存少量文本，以便识别随后到达的工具调用。
ANSWER_FLUSH_CHARS = 100


def _args_text(args: dict) -> str:
    """工具参数 → 界面上那一行说明（单参数只给值，多参数写成 名=值；不直接摆 dict，避免 repr 泄漏）。"""
    if not args:
        return ""
    if len(args) == 1:
        return str(next(iter(args.values())))[:120]
    return " · ".join(f"{k}={v}" for k, v in args.items())[:120]


def _tool_hits(name: str, content: str) -> str:
    """工具返回结果的读数：知识库工具按空行数出片段条数，Tavily 不解析、只报字数（不猜假条数）。"""
    if name == search_knowledge_base.name:
        n = len(re.findall(r"(?m)^\[\d+\]（来源:", content))
        if content.startswith("知识库中没有找到相关内容"):
            return "知识库未命中"
        return f"找到 {n} 条片段"
    return f"返回 {len(content)} 字"


async def run_agent_events(message: str, session_id: str) -> AsyncIterator[dict]:
    """隔离一轮工具引用上下文，并在消费者关闭时释放图。"""
    token = _citations.set(CitationRegistry())
    loop_token = _writer_loop.set(asyncio.get_running_loop())
    try:
        async with aclosing(_run_agent_events(message, session_id)) as stream:
            async for event in stream:
                yield event
    finally:
        _writer_loop.reset(loop_token)
        _citations.reset(token)


async def _run_agent_events(message: str, session_id: str) -> AsyncIterator[dict]:
    """Agent 的流式事件：边跑边报它在干什么（帧格式与知识库问答一致），工具调用从 updates 拿、回答字流从 messages 拿。"""
    emitter = S.StepEmitter()
    history = trim_history(await asyncio.to_thread(memory.get_history, session_id))
    # 已报过的工具结果，必须去重：updates 下同批 ToolMessage 会重复出现。
    reported: set[str] = set()
    # tool_call_id → 这次的查询词。结果回来时用它把"查到了什么"和"查的是哪句"配上。
    pending: dict[str, str] = {}
    hits_found: list[dict] = []
    # 每轮检索读数汇总，后一轮覆盖前一轮同名字段（最后一次检索决定进 prompt 的片段）。
    retrieve_trace: dict = {}
    answer = ""
    buffered = ""
    stream_direct = False
    narrating = False

    yield emitter(S.ICON_THINK, "正在思考...", "")

    async with aclosing(search_agent.astream(
        {"messages": [*history, HumanMessage(content=message)]},
        stream_mode=["messages", "updates", "custom"],
        config={"recursion_limit": 16},
    )) as graph_events:
        async for mode, chunk in graph_events:
            if mode == "custom":
                stage = chunk.get("stage")
                if stage == "kb_hits":
                    hits_found.extend(chunk.get("hits") or [])
                    retrieve_trace.update(chunk.get("trace") or {})
                    continue
                icon, label, detail = S.stage_frame(stage, chunk.get("stats") or {})
                yield emitter(icon, label, detail)
                continue

            if mode == "messages":
                msg_chunk, meta = chunk
                if not (
                    isinstance(msg_chunk, AIMessageChunk)
                    and meta.get("langgraph_node") != "tools"
                ):
                    continue

                # 工具调用事件可能没有正文，必须先检查工具调用。
                if getattr(msg_chunk, "tool_call_chunks", None):
                    narrating = True
                    buffered = ""
                    continue

                if narrating or not msg_chunk.content:
                    continue

                # 暂存调工具前的文本，避免将模型的工具说明当作答案。
                if stream_direct:
                    answer += msg_chunk.content
                    yield {"content": msg_chunk.content}
                    continue

                buffered += msg_chunk.content
                if len(buffered) >= ANSWER_FLUSH_CHARS:
                    stream_direct = True
                    answer += buffered
                    yield {"content": buffered}
                    buffered = ""
                continue

            for node, update in chunk.items():
                for m in (update or {}).get("messages") or []:
                    tool_calls = getattr(m, "tool_calls", None) or []
                    for call in tool_calls:
                        _, label = _tool_label(call.get("name", ""))
                        args = call.get("args") or {}
                        # 按调用 ID 匹配查询与结果，兼容同一工具的并发调用。
                        pending[call.get("id") or ""] = _args_text(args)
                        yield emitter(S.ICON_TOOL, f"调用{label}", _args_text(args))

                    if type(m).__name__ == "ToolMessage":
                        name = getattr(m, "name", "") or ""
                        tcid = getattr(m, "tool_call_id", "") or ""
                        key = f"{name}:{tcid}"
                        if key in reported:
                            continue
                        reported.add(key)
                        icon, label = _tool_label(name)
                        hits = _tool_hits(name, m.content or "")
                        asked = pending.get(tcid, "")
                        yield emitter(icon, f"{label}完成", f"{hits} · {asked}".strip(" ·"))

                if node == "model":
                    # 回答比阈值短时一直在攒着，这里补放（调工具那轮已清空不会走到这）。
                    if buffered and not narrating:
                        answer += buffered
                        yield {"content": buffered}
                    buffered = ""
                    stream_direct = False
                    narrating = False


    # 按 (来源, 正文) 去重保留先出现的：并发检索会重复命中同一片段，步骤栏已说清查了两次。
    seen: set = set()
    unique_hits: list[dict] = []
    for h in hits_found:
        key = h.get("citation_id") or (str(h.get("source") or ""), str(h.get("text") or ""))
        if key in seen:
            continue
        seen.add(key)
        unique_hits.append(h)

    # 再按重排分全局排序（多轮命中首尾相接会乱序）；分数缺失的放最后，不当 0 分（那是"未知"不是"不相关"）。
    unique_hits.sort(
        key=lambda h: (
            h.get("rerank_score") is not None,
            h.get("rerank_score") or 0.0,
        ),
        reverse=True,
    )

    yield emitter(S.ICON_ANSWER, "回答完成", "")

    # 先保存会话，调用方收到收尾帧后可能立即中止读取。
    await asyncio.to_thread(record_turn, session_id, message, answer)

    yield {"result": {"answer": answer, "hits": unique_hits, "trace": retrieve_trace}}
