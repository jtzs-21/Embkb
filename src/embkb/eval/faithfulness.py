"""生成层评测：用 LLM 当裁判打忠实度（faithfulness）与切题度（relevancy），统计答上率/拒绝率。"""
import asyncio

from langchain_core.messages import HumanMessage

from embkb.eval.dataset import all_cases, load_dataset, validate_corpus
from embkb.llm.client import chat_model
from embkb.rag.evidence import pack_evidence
from embkb.rag.rag import ask_rag

# 回答「拒绝」的标记词（生成 prompt 里约定用这句拒答）
REJECT_KEYWORDS = ["未找到", "无法回答", "没有找到", "无法提供"]

JUDGE_PROMPT = (
    "你是 RAG 忠实度评估员。判断【回答】是否忠实于【检索上下文】——"
    "即回答里的每个论断（事实/数字/结论）都能在上下文中找到依据。\n"
    "打分规则（只输出一个 0~1 的数字，不要解释）：\n"
    "- 1.0：所有论断都能被上下文支持；或回答是「未找到相关内容」这类拒绝且上下文确实与问题无关\n"
    "- 0.7：大部分有依据，少数无依据\n"
    "- 0.3：大部分无依据（编造）\n"
    "- 0.0：完全编造，与上下文无关；或答非所问\n"
    "\n"
    "【检索上下文】\n"
    "{context}\n"
    "\n"
    "【回答】\n"
    "{answer}\n"
    "\n"
    "忠实度："
)


JUDGE_RELEVANCY_PROMPT = (
    "你是答案相关性评估员。判断【回答】是否直接回应了【问题】——"
    "即回答是否抓住了问题的核心，有没有答非所问或跑题。\n"
    "打分规则（只输出一个 0~1 的数字，不要解释）：\n"
    "- 1.0：回答直接、完整地回应了问题\n"
    "- 0.7：回答相关，但只覆盖问题的一部分，或稍微偏题\n"
    "- 0.3：回答与问题只有模糊关联，泛泛而谈\n"
    "- 0.0：回答与问题完全无关（答非所问）\n"
    "\n"
    "【问题】\n"
    "{question}\n"
    "\n"
    "【回答】\n"
    "{answer}\n"
    "\n"
    "切题度："
)


def is_rejected(answer: str) -> bool:
    """回答是否是「拒绝」形式（说未找到，而非真正作答）。"""
    return any(k in answer for k in REJECT_KEYWORDS)


def _parse_score(text: str) -> float | None:
    """从裁判输出里提取 0~1 的分数（容忍多余文字）。"""
    for token in text.replace(",", " ").split():
        try:
            val = float(token)
            if 0.0 <= val <= 1.0:
                return val
        except ValueError:
            continue
    return None


async def judge_faithfulness(context: str, answer: str) -> float | None:
    """裁判 LLM 判断回答忠实度，返回 0~1 分数。"""
    prompt = JUDGE_PROMPT.format(context=context, answer=answer)
    resp = await chat_model.ainvoke([HumanMessage(content=prompt)])
    return _parse_score(resp.content)


async def judge_relevancy(question: str, answer: str) -> float | None:
    """裁判 LLM 判断回答切题度，返回 0~1 分数。"""
    prompt = JUDGE_RELEVANCY_PROMPT.format(question=question, answer=answer)
    resp = await chat_model.ainvoke([HumanMessage(content=prompt)])
    return _parse_score(resp.content)


async def eval_one(question: str, auto_merge: bool = True) -> tuple[str, bool, float | None, float | None]:
    """跑一次 RAG（检索+生成），返回 (回答, 是否拒绝, 忠实度, 切题度)。"""
    answer, hits = await ask_rag(question, top_k=3, auto_merge=auto_merge)
    # 给裁判的上下文必须和生成时看到的一模一样，用同一个 pack_evidence 装（截断会系统性低估忠实度）。
    context = pack_evidence(hits).text
    faith = await judge_faithfulness(context, answer)
    rel = None if is_rejected(answer) else await judge_relevancy(question, answer)
    return answer, is_rejected(answer), faith, rel


async def run_group(title: str, questions: list[str], auto_merge: bool = True, *, expect: str = "answer") -> None:
    """跑一组问题，统计答上率/拒绝率 + 平均忠实度/切题度。expect 决定这组的判据文案。"""
    answered, rejected, total_faith, valid_faith, total_rel, valid_rel = 0, 0, 0.0, 0, 0.0, 0
    print(f"\n=== {title}（{len(questions)} 问）===")
    for q in questions:
        answer, rejected_flag, faith, rel = await eval_one(q, auto_merge=auto_merge)
        if rejected_flag:
            rejected += 1
        else:
            answered += 1
        if faith is not None and not rejected_flag:
            total_faith += faith
            valid_faith += 1
        if rel is not None:
            total_rel += rel
            valid_rel += 1
        fmt_faith = f"{faith:.2f}" if faith is not None else "-"
        fmt_rel = f"{rel:.2f}" if rel is not None else "-"
        print(f"  {q[:30]:<30} {'拒' if rejected_flag else '答'} 忠实={fmt_faith} 切题={fmt_rel}")
    n = len(questions)
    if expect == "reject":
        print(f"  → 拒绝率: {rejected}/{n} = {rejected / n:.2f}（高=防幻觉有效）")
    elif expect == "clarify":
        print(f"  → 未直接作答: {rejected}/{n}（拒答≠澄清，须看正文有没有点出缺失条件）")
    else:
        print(f"  → 答上率: {answered}/{n} = {answered / n:.2f}（低=检索召回不足）")
    if valid_faith:
        print(f"  → 答上问题平均忠实度: {total_faith / valid_faith:.2f}（低=编造）")
    if valid_rel:
        print(f"  → 答上问题平均切题度: {total_rel / valid_rel:.2f}（低=答非所问）")


async def main() -> None:
    import sys

    sys.stdout.reconfigure(encoding="utf-8")

    auto_merge = "--no-merge" not in sys.argv
    tag = "" if auto_merge else "，auto-merging 关"

    # 此入口仅测单轮生成；追问使用已补全查询，多轮指代能力须用 rag_regression 测试。
    dataset = load_dataset()
    validate_corpus(dataset, check_files=True)
    cases = all_cases(dataset)
    sample = [case for case in cases if case["must_retrieve_sources"]]
    normal = [case.get("retrieval_query") or case["question"] for case in sample]
    refuse = [case["question"] for case in cases if case["expected_behavior"] == "refuse"]
    clarify = [case["question"] for case in cases if case["expected_behavior"] == "clarify" and not case["answerable"]]

    await run_group(f"可答题（{len(normal)} 问{tag}）", normal, auto_merge=auto_merge)
    await run_group(f"库外题（{len(refuse)} 问{tag}）", refuse, auto_merge=auto_merge, expect="reject")
    await run_group(f"缺条件的纯澄清题（{len(clarify)} 问{tag}）", clarify, auto_merge=auto_merge, expect="clarify")


if __name__ == "__main__":
    asyncio.run(main())
