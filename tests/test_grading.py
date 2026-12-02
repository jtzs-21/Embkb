"""`resolve_route` 裁决规则单元测试（纯函数、不联网）；不测要真调 LLM 的 `classify_complexity`/`grade_evidence`。"""

import pytest

from embkb.rag.grading import (
    REJECT_ANSWER,
    ComplexityResult,
    EvidenceGrade,
    grade_to_trace,
    resolve_route,
)


def _grade(relevance: str, answerability: str) -> EvidenceGrade:
    return EvidenceGrade(relevance=relevance, answerability=answerability, confidence=0.9)


# --- 拒答：只有"跑题"这一种 ----------------------------------------------

def test_no_hits_is_refused():
    """一条都没检索到 —— 没有任何依据，只能拒。"""
    assert resolve_route(_grade("none", "none"), has_hits=False) == "no_knowledge"


def test_off_topic_hits_are_refused():
    """检索到了，但讲的是另一件事。这是唯一会拒的情况。"""
    assert resolve_route(_grade("none", "none"), has_hits=True) == "no_knowledge"
    assert resolve_route(_grade("none", "partial"), has_hits=True) == "no_knowledge"
    assert resolve_route(_grade("none", "sufficient"), has_hits=True) == "no_knowledge"


# --- 生成：相关性不是 none 就答 ------------------------------------------

@pytest.mark.parametrize(
    "relevance, answerability",
    [
        ("strong", "sufficient"),
        ("strong", "partial"),
        ("strong", "none"),
        ("weak", "sufficient"),
        ("weak", "partial"),
        ("weak", "none"),
    ],
)
def test_any_relevance_beyond_none_answers(relevance, answerability):
    """除了 `none`，任何相关性/可答性组合都要答（answerability 不参与决策，不能一票否决）。"""
    assert resolve_route(_grade(relevance, answerability), has_hits=True) == "answer"


def test_weak_evidence_is_answered_not_refused():
    """命中要点但没说全的片段（weak/strong+partial）必须拿去生成，不能判拒答。"""
    assert resolve_route(_grade("weak", "partial"), has_hits=True) == "answer"
    assert resolve_route(_grade("strong", "partial"), has_hits=True) == "answer"


# --- 契约：拒答文案必须能被评测认出来 ------------------------------------

def test_reject_answer_matches_faithfulness_eval_keywords():
    """拒答文案必须含「未找到」——`eval/faithfulness.py` 靠它认拒答，文案改了评测会把拒答误算成答上。"""
    assert "未找到" in REJECT_ANSWER


# --- trace 摊平 ----------------------------------------------------------

def test_grade_to_trace_carries_readings_and_complexity():
    trace = grade_to_trace(
        _grade("strong", "sufficient"),
        ComplexityResult(complexity="simple", reason="单个事实查询"),
    )
    assert trace["evidence_relevance"] == "strong"
    assert trace["evidence_answerability"] == "sufficient"
    assert trace["complexity"] == "simple"
    assert trace["complexity_reason"] == "单个事实查询"


def test_grade_to_trace_without_complexity_omits_those_keys():
    """没走分类的路（例如本地快路）不该凭空多出 complexity 字段（前端按字段存在与否决定显不显示那一行）。"""
    trace = grade_to_trace(_grade("weak", "partial"))
    assert "complexity" not in trace
    assert trace["evidence_answerability"] == "partial"


@pytest.mark.parametrize("extra", [{}, {"missing_information":["型号"]}, {"clarification_question":"请提供型号？"}])
def test_clarification_requires_both_missing_conditions_and_a_followup(extra):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ComplexityResult(complexity="simple", needs_clarification=True, **extra)
