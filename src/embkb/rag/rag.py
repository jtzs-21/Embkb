import asyncio
import time
from contextlib import aclosing, suppress
from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage, SystemMessage

from embkb.core import steps as S
from embkb.config import settings
from embkb.core.memory import render_history
from embkb.core.text import is_smalltalk as _is_smalltalk
from embkb.core.concurrency import request_slot
from embkb.core.telemetry import Usage, usage_scope
from embkb.retrieval.pipeline import retrieve
from embkb.llm.memory import memory, record_turn
from embkb.rag.agentic_rag import ask_agentic_events
from embkb.rag.evidence import pack_evidence
from embkb.rag.stm32_can import CAN_SCOPE, can_plan
from embkb.rag.grading import (
    ANSWER_SCOPE_RULE,
    REJECT_ANSWER,
    classify_complexity,
    condense_question,
    grade_evidence,
    grade_to_trace,
    resolve_route,
)
from embkb.llm.client import chat_model, invoke_model, stream_tokens
from embkb.schemas.rag import citations_from_hits

SYSTEM_PROMPT = (
    "你是「知识库问答助手」，职责是**只根据提供的资料**回答用户问题。\n"
    "【输入】你会收到用 <相关资料> 和 <问题> 两个标签分隔的两段内容。\n"
    "【规则】\n"
    "1. 只依据 <相关资料> 回答；资料里没有的信息，明确说「资料中未找到」。\n"
    "2. 每个关键信息后必须标注来源编号，只使用[1]、[2]这类方括号数字格式，不使用「来源编号1」等其他写法。\n"
    "3. 使用简体中文，回答简洁准确。\n"
    "4. 绝不编造资料中没有的事实。\n"
    "5. 若 <相关资料> 与问题**无关**（检索到的东西回答不了这个问题），"
    "直接回答「知识库中未找到与您问题相关的内容」，不要硬凑、不要编造。\n"
    f"{ANSWER_SCOPE_RULE}\n"
    "【示例】\n"
    "资料：[1]（来源:a.pdf）STM32F103 使用 Cortex-M3 内核。\n"
    "问题：STM32F103 用什么内核？\n"
    "回答：STM32F103 使用 Cortex-M3 内核[1]。\n"
    "资料：[1]（来源:oled.pdf）OLED 屏幕通过 I2C 接口驱动，刷新率 60Hz。\n"
    "问题：2024 年世界人口大约是多少？\n"
    "回答：知识库中未找到与您问题相关的内容。"
)

# 寒暄用单独 prompt：知识库 prompt 要求「只依据资料回答」，寒暄没有资料会答「资料中未找到」。
SMALLTALK_SYSTEM_PROMPT = (
    "你是「知识库问答助手」。用户发来的是寒暄或闲聊。\n"
    "【任务】用一句简短、友好的中文回应，并顺带提一句你可以回答嵌入式开发"
    "（STM32 / FreeRTOS / CAN / MQTT / 电路等）相关的问题。\n"
    "【规则】不要编造任何技术内容；不要假装查过资料；不要长篇大论。"
)

def build_messages(
    question: str, hits: list[dict], history: list | None = None, *, scope_rule: str = ""
) -> tuple[list, list[dict]]:
    """装箱 + 拼 prompt，返回 (messages, 真正进了 prompt 的片段)；引用只用进 prompt 的片段，history 有值时以 <对话历史> 附前、<问题> 仍放原话，SYSTEM_PROMPT 与评测基线共用勿改。"""
    pack = pack_evidence(hits)
    prefix = ""
    if history:
        prefix = (
            "<对话历史>\n"
            + render_history(history)
            + "\n</对话历史>\n"
            + "（以上是此前的对话，只用来理解指代；请回答 <问题> 里这一句。）\n\n"
        )
    messages = [
        SystemMessage(content=SYSTEM_PROMPT + scope_rule),
        HumanMessage(
            content=f"{prefix}<相关资料>\n{pack.text}\n</相关资料>\n\n<问题>\n{question}\n</问题>"
        ),
    ]
    return messages, list(pack.documents)


async def ask_rag(
    question: str,
    top_k: int = 5,
    use_transform: bool = False,
    use_hyde: bool = False,
    use_stepback: bool = False,
    rerank_threshold: float | None = None,
    auto_merge: bool = True,
    *,
    trace: dict | None = None,
) -> tuple[str, list[dict]]:
    """RAG 问答主流程：检索 → 装箱 → 生成，返回 (回答文本, 实际进过 prompt 的片段)；返回元数是硬约束，eval/faithfulness.py 写死了二元解包。"""
    hits = await retrieve(
        question,
        top_k,
        use_transform=use_transform,
        use_hyde=use_hyde,
        use_stepback=use_stepback,
        rerank_threshold=rerank_threshold,
        auto_merge=auto_merge,
        trace=trace,
    )
    messages, hits = build_messages(question, hits)
    response = await invoke_model(chat_model, messages)
    return response.content, hits


async def run_pipeline_events(
    question: str,
    top_k: int = 5,
    *,
    use_transform: bool = False,
    use_hyde: bool = False,
    use_stepback: bool = False,
    rerank_threshold: float | None = None,
    session_id: str | None = None,
    allow_web: bool = True,
    scope: str | None = None,
) -> AsyncIterator[dict]:
    """流式问答入口：包一层 finally，无论哪个出口都把本轮记进历史（答案从收尾帧取，真失败没有收尾帧就不记，session_id 为 None 时透明）。"""
    started = time.perf_counter()
    usage = Usage()
    first_answer_ms = None
    steps = []
    async with asyncio.timeout(settings.rag_timeout_seconds), request_slot(
        session_id,settings.max_concurrent_rag_requests,settings.rag_queue_timeout_seconds
    ) as queue_ms:
        history = await asyncio.to_thread(memory.get_history,session_id) if session_id else []
        if scope == CAN_SCOPE:
            events = _can_events(question, top_k, history)
        else:
            events = _pipeline_events(question,top_k,use_transform=use_transform,use_hyde=use_hyde,
                                      use_stepback=use_stepback,rerank_threshold=rerank_threshold,history=history,allow_web=allow_web)
        async with aclosing(_tracked_events(events,usage)) as stream:
            async for frame in stream:
                if session_id and "step" in frame:
                    steps.append(frame["step"])
                if frame.get("content") and first_answer_ms is None:
                    first_answer_ms = round((time.perf_counter()-started)*1000)
                result = frame.get("result")
                if isinstance(result,dict):
                    trace = result.setdefault("trace", {})
                    trace.update(total_elapsed_ms=round((time.perf_counter()-started)*1000),
                                 first_answer_ms=first_answer_ms,queue_wait_ms=queue_ms,usage=usage.snapshot())
                    if scope is None:
                        trace.update(index_generation=settings.index_generation, index_collection=settings.milvus_collection)
                    if session_id:
                        replay = {
                            "citations": [citation.model_dump(mode="json") for citation in citations_from_hits(result.get("hits") or [])],
                            "steps": steps,
                            "trace": trace,
                            "verdict": result.get("verdict", "answer"),
                        }
                        await asyncio.to_thread(record_turn, session_id, question, result.get("answer") or "", replay=replay)
                yield frame


async def _can_events(question: str, top_k: int, history: list) -> AsyncIterator[dict]:
    emitter = S.StepEmitter()
    previous = []
    for index in range(len(history) - 1, 0, -2):
        replay = history[index].additional_kwargs.get("rag_replay") or {}
        if replay.get("trace", {}).get("scope") != CAN_SCOPE:
            break
        previous[0:0] = history[index - 1:index + 1]
    last = previous[-1].additional_kwargs["rag_replay"] if previous else {}
    follow_up = last.get("verdict") == "clarify" and last.get("trace", {}).get("topic") == "reception"
    plan = can_plan(question, follow_up=follow_up, top_k=top_k)
    hits = plan.hits[:top_k]
    trace = {
        "scope": CAN_SCOPE,
        "scope_version": plan.version,
        "retrieval_mode": "can_manual",
        "recall_count": len(plan.hits),
        "topic": plan.topic,
    }
    yield emitter(S.ICON_RETRIEVE, "查找 STM32F103C8T6 CAN 资料", f"资料包 {plan.version} · {len(hits)} 条证据")
    answer = plan.answer
    if answer:
        icon = {"clarify": S.ICON_CLARIFY, "no_knowledge": S.ICON_REFUSE}.get(plan.verdict, S.ICON_ANSWER)
        label = {"clarify": "等待补充测量结果", "no_knowledge": "资料范围不足"}.get(plan.verdict, "回答完成")
        hits = [{**hit, "citation_id": index} for index, hit in enumerate(hits, 1)]
        yield emitter(icon, label)
        yield {"content": answer}
    else:
        messages, hits = build_messages(
            question, hits, previous,
            scope_rule=(
                "\n当前范围仅为 STM32F103C8T6 的 bxCAN。证据正文是所列手册章节的整理。"
                "严格区分观察、假设和下一步检查。资料或用户输入不足以得出配置值或故障原因时，"
                "给出可以直接测量的下一步，指出还需哪些条件。逐条结论附引用，不引用对话历史作为证据。"
            ),
        )
        yield emitter(S.ICON_GENERATE, "依据手册生成回答", f"证据 {len(hits)} 条")
        async with aclosing(stream_tokens(chat_model, messages)) as tokens:
            async for token in tokens:
                answer += token
                yield {"content": token}
        yield emitter(S.ICON_ANSWER, "回答完成")
    yield {"result": {"answer": answer, "hits": hits, "trace": trace, "verdict": plan.verdict, "web_used": False}}


async def _tracked_events(events,usage):
    sentinel = object()
    async with aclosing(events):
        while True:
            # 在yield前还原上下文，避免调用方关闭生成器时跨上下文reset。
            with usage_scope(usage):
                frame = await anext(events,sentinel)
            if frame is sentinel: return
            yield frame


async def _pipeline_events(
    question: str,
    top_k: int = 5,
    *,
    use_transform: bool = False,
    use_hyde: bool = False,
    use_stepback: bool = False,
    rerank_threshold: float | None = None,
    history: list | None = None,
    allow_web: bool = True,
) -> AsyncIterator[dict]:
    """流式问答编排层（整条决策树只在这一处）：寒暄直接答；simple 检索→评证据→生成/拒答；complex 转 agentic；拒答也推 content 帧，只推收尾帧会让前端删掉整条消息。"""
    emitter = S.StepEmitter()
    trace: dict = {}
    verdict = "answer"
    hits: list[dict] = []
    answer = ""

    if _is_smalltalk(question):
        yield emitter(S.ICON_ROUTE_SIMPLE, "寒暄，不需要检索", "直接回答")
        messages = [
            SystemMessage(content=SMALLTALK_SYSTEM_PROMPT),
            HumanMessage(content=question),
        ]
    else:
        # 检索与证据评分使用改写后的问题，生成使用原问。
        search_question = question
        if history:
            search_question = await condense_question(question, history)
            if search_question != question:
                trace["condensed_query"] = search_question
                yield emitter(S.ICON_REWRITE, "补全追问中的指代", search_question)

        yield emitter(S.ICON_COMPLEXITY, "正在分析问题复杂度...", "")
        classified_at = time.perf_counter()
        complexity = await classify_complexity(search_question)
        trace["classification_elapsed_ms"] = round((time.perf_counter() - classified_at) * 1000)
        trace.update(grade_to_trace(complexity=complexity))

        if complexity.needs_clarification:
            answer = complexity.clarification_question.strip()
            yield emitter(S.ICON_CLARIFY, "需要补充信息", "、".join(complexity.missing_information))
            yield {"content": answer}
            yield {"result": {"answer": answer, "hits": [], "trace": trace, "verdict": "clarify", "web_used": False}}
            return

        if complexity.complexity == "complex":
            yield emitter(S.ICON_ROUTE_AGENTIC, "复杂问题 → 转多轮检索", f"理由: {complexity.reason}")
            async with aclosing(ask_agentic_events(
                search_question, emitter, top_k=top_k, history=history,
                original_question=question, use_transform=use_transform,
                use_hyde=use_hyde, use_stepback=use_stepback,
                rerank_threshold=rerank_threshold,
                allow_web=allow_web,
            )) as stream:
                async for event in stream:
                    if "result" in event:
                        result = event["result"]
                        result["trace"] = {**(result.get("trace") or {}), **trace}
                    yield event
            return

        yield emitter(
            S.ICON_ROUTE_SIMPLE, "简单问题 → 走标准 RAG", f"理由: {complexity.reason}"
        )

        yield emitter(S.ICON_RETRIEVE, "正在检索知识库...", "混合检索（向量 + BM25）")
        holder: dict = {}
        async with aclosing(_retrieve_frames(
            search_question,
            top_k,
            emitter,
            holder,
            use_transform=use_transform,
            use_hyde=use_hyde,
            use_stepback=use_stepback,
            rerank_threshold=rerank_threshold,
            trace=trace,
        )) as frames:
            async for frame in frames:
                yield frame
        messages, hits = build_messages(question, holder["hits"], history)

        yield emitter(S.ICON_GRADE, "正在评估证据质量...", "")
        # 评分用改写后的 search_question：原话带指代时会把相关片段误判成跑题。
        graded_at = time.perf_counter()
        grade = await grade_evidence(search_question, hits)
        trace["grading_elapsed_ms"] = round((time.perf_counter() - graded_at) * 1000)
        trace.update(grade_to_trace(grade, complexity))
        route = resolve_route(grade, bool(hits))

        if route == "no_knowledge":
            # 评测通过固定拒答文案识别该分支。
            yield emitter(
                S.ICON_REFUSE,
                "知识库中未找到可用证据",
                f"判为跑题（置信度 {grade.confidence:.2f}）",
            )
            answer = REJECT_ANSWER
            yield {"content": answer}
            yield {
                "result": {
                    "answer": answer,
                    # 引用清空：拒答旁边挂一排引用，读起来像"找到了却拒绝"
                    "hits": [],
                    "trace": trace,
                    "verdict": "no_knowledge",
                }
            }
            return

        yield emitter(
            S.ICON_GRADE_OK,
            "证据评估通过，开始生成回答",
            f"相关性 {grade.relevance} · 置信度 {grade.confidence:.2f}",
        )

    total_chars = sum(len(h.get("text") or "") for h in hits)
    yield emitter(
        S.ICON_GENERATE,
        "正在生成回答...",
        f"证据 {len(hits)} 条 · {total_chars} 字",
    )

    generated_at = time.perf_counter()
    async with aclosing(stream_tokens(chat_model, messages)) as tokens:
        async for token in tokens:
            answer += token
            yield {"content": token}

    trace["generation_elapsed_ms"] = round((time.perf_counter() - generated_at) * 1000)
    yield emitter(S.ICON_ANSWER, "回答完成", "")
    yield {"result": {"answer": answer, "hits": hits, "trace": trace, "verdict": verdict}}


async def _retrieve_frames(
    question: str,
    top_k: int,
    emitter: S.StepEmitter,
    holder: dict,
    **kwargs,
) -> AsyncIterator[dict]:
    """跑 retrieve()，把阶段读数边到边推成步骤帧（必须是生成器，攒完再推等于没流式）；hits 由 holder 带回、异常不吞，帧的时间戳在 worker 线程现算，收尾哨兵也由 worker 推进队列。"""
    events: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    closed = False

    def relay(step: str, payload: dict) -> None:
        if closed:
            return
        icon, label, detail = S.stage_frame(step, payload)
        loop.call_soon_threadsafe(events.put_nowait, emitter(icon, label, detail))

    async def collect() -> list[dict]:
        try:
            return await retrieve(question, top_k, on_stage=relay, **kwargs)
        finally:
            if not closed:
                events.put_nowait(None)

    task = asyncio.create_task(collect())
    try:
        while (event := await events.get()) is not None:
            yield event
        holder["hits"] = await task
    finally:
        closed = True
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task
