"""验证母集身份、支撑切片、五档配比与计分语义。"""

from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from embkb.eval.dataset import Case, Dataset, EVALUATION_DIR, all_cases, derived_views, load_dataset, question_id, validate_corpus
from embkb.eval.metrics import METRICS, aggregate, score_case


def case_data():
    question = "该设备的采样频率是多少？"
    return {
        "id": question_id(question), "question": question,
        "expected_behavior": "answer",
        "must_include_points": ["采样频率为 128Hz"],
        "reference_answer": "128 Hz",
        "must_retrieve_sources": ["sensor.md#3.2 采样"],
        "evidence": [{"source": "sensor.md#3.2 采样", "quote": "该设备采样频率为128 Hz。"}],
        "difficulty": "hard", "tier": "hard",
        "category": "single_fact", "domain": "sensor",
    }


def test_master_ids_and_derived_views_are_unique_and_current():
    dataset = load_dataset()
    validate_corpus(dataset, check_files=True)
    assert len({case.id for case in dataset.cases}) == len(dataset.cases)
    assert all(case.review_status in {"verified", "auto_reviewed"} for case in dataset.cases)
    for path, rows in derived_views(dataset).items():
        assert json.loads(path.read_text(encoding="utf-8")) == rows
        assert len({row["id"] for row in rows}) == len(rows)
    assert len(all_cases(dataset)) == len(dataset.cases)  # 评测一律跑全量题库，不再有子集
    assert all(row["history"] == [message.model_dump() for message in case.history]
               for row, case in zip(all_cases(dataset), dataset.cases, strict=True))
    assert len({case["domain"] for case in all_cases(dataset)}) >= 10  # 语料覆盖决定域数，不硬编码
    assert {case.tier for case in dataset.cases} == {"simple", "hard", "out_of_scope", "adversarial", "dirty"}


@pytest.mark.parametrize("change", ["identity", "missing_must_include", "missing_sources", "refuse_with_evidence", "unanswerable_out_of_scope"])
def test_invalid_gold_cannot_enter_the_master(change):
    data = case_data()
    if change == "identity": data["question"] = "换成别的问题"
    elif change == "missing_must_include": data["must_include_points"] = []
    elif change == "missing_sources":
        data["must_retrieve_sources"] = []
        data["evidence"] = []
    elif change == "refuse_with_evidence": data["expected_behavior"] = "refuse"
    else:
        data["tier"] = "out_of_scope"
        data["difficulty"] = "medium"
    with pytest.raises(ValidationError): Case.model_validate(data)


def test_unknown_document_chunks_are_not_positive():
    case = Case.model_validate(case_data()).view()
    score = score_case(case, [{"source":"sensor.md","text":"该设备采样频率为128 Hz。"},{"source":"unreviewed.md","text":"unknown"}], 5)
    assert score["doc_hit"] == 1
    assert score["doc_precision"] == 0.5
    assert score["doc_recall"] == 1
    unknown = score_case(case, [{"source":"unreviewed.md","text":"unknown"}], 5)
    assert unknown["doc_hit"] == 0
    assert unknown["doc_precision"] == 0
    assert unknown["doc_recall"] == 0
    assert unknown["doc_mrr"] == 0


def test_section_layer_requires_the_chunk_to_land_in_the_annotated_section():
    from embkb.eval.sections import anchor_text, parse_sections
    case = Case.model_validate(case_data()).view()
    spans = {"sensor.md": tuple(parse_sections("## 3.2 采样\n该设备采样频率为128 Hz。后续说明。\n## 5 校准\n校准流程说明。\n"))}
    hit = [{"source":"sensor.md","text":"该设备采样频率为128 Hz。"}]
    score = score_case(case, hit, 5, sections=spans)
    assert score["doc_hit"] == 1 and score["section_hit"] == 1 and score["section_coverage"] == 1
    # 同一文档的错误章节：doc 层命中，section 与 evidence 层都不命中
    wrong = score_case(case, [{"source":"sensor.md","text":"校准流程说明。"}], 5, sections=spans)
    assert wrong["doc_hit"] == 1 and wrong["section_hit"] == 0 and wrong["evidence_hit"] == 0
    # 章节标注对不上任何标题时，该切片不进 section 分母
    label = anchor_text("不存在的章节")
    empty_spans = {"sensor.md": ({"title": label, "body": anchor_text("别的正文。")},)}
    na = score_case(case, hit, 5, sections={"sensor.md": ()})
    assert na["section_hit"] is None and na["section_coverage"] is None
    assert na["doc_hit"] == 1


def test_real_corpus_section_labels_resolve_against_markdown_headings():
    from embkb.eval.sections import choose_span, doc_sections
    for case in load_dataset().cases:
        for item in case.evidence:
            assert choose_span(item.locator, doc_sections(item.doc_id)) is not None, case.id


def test_cases_without_supporting_passages_are_not_scored():
    case = {"id":"refuse","question":"量子计算机今年的售价是多少？","supporting_passages":[]}
    metrics = score_case(case, [{"source":"any.md","text":"无关内容"}], 5)
    assert set(metrics.values()) == {None} and set(metrics) == set(METRICS)


def test_evidence_validation_rejects_quotes_cut_mid_sentence(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from embkb.eval import dataset as dataset_module
    doc = tmp_path / "doc.md"
    doc.write_text("## 1 采样\n该设备的采样频率为128 Hz，并且支持多档配置。\n", encoding="utf-8")
    monkeypatch.setattr(dataset_module, "CORPUS_DIR", tmp_path)
    data = case_data()
    data["evidence"] = [{"source": "doc.md#1 采样", "quote": "该设备的采样频率为128 Hz"}]
    data["must_retrieve_sources"] = ["doc.md#1 采样"]
    assert dataset_module.validate_evidence(SimpleNamespace(cases=[Case.model_validate(data)])) == 1
    data["evidence"] = [{"source": "doc.md#1 采样", "quote": "该设备的采样频率为128 Hz，并"}]
    with pytest.raises(ValueError, match="截断"):
        dataset_module.validate_evidence(SimpleNamespace(cases=[Case.model_validate(data)]))


def test_aggregate_excludes_cases_without_supporting_passages_from_denominator():
    scored = {"id":"scored","domain":"sensor","metrics":{str(k):score_case(Case.model_validate(case_data()).view(), [{"source":"sensor.md","text":"该设备采样频率为128 Hz。"}], k) for k in [3, 5]}}
    refused = {"id":"refused","domain":"misc","metrics":{str(k):score_case({"supporting_passages":[]}, [], k) for k in [3, 5]}}
    summary = aggregate([scored, refused], [3, 5])
    assert summary["questions"] == 2 and summary["evaluated"] == 2
    assert summary["retrieval_questions"] == 1
    assert summary["5"]["doc_hit"] == 1 and summary["5"]["doc_hit_n"] == 1
    assert summary["5"]["evidence_hit_n"] == 1
    assert set(summary["5"]["domains"]) == {"sensor"}


def test_hitting_a_manual_does_not_imply_hitting_answer_evidence():
    case = Case.model_validate(case_data()).view()
    score = score_case(case, [{"source":"sensor.md","text":"这是同一手册中与采样频率无关的章节。"}], 5)
    assert score["doc_hit"] == 1
    assert score["evidence_hit"] == 0
    assert score["complete_evidence"] == 0


def test_multi_document_evidence_requires_all_passages():
    data = case_data()
    data["must_retrieve_sources"].append("power.md")
    data["evidence"].append({"source": "power.md", "quote": "该设备的供电电压为3.3 V。"})
    case = Case.model_validate(data).view()
    one = [{"source":"sensor.md","text":"该设备采样频率为128 Hz。"}]
    assert score_case(case, one, 5)["evidence_coverage"] == 0.5
    assert score_case(case, one, 5)["complete_evidence"] == 0
    both = [*one, {"source":"power.md","text":"该设备的供电电压为3.3 V。"}]
    assert score_case(case, both, 5)["complete_evidence"] == 1


def test_followup_queries_only_resolve_context_without_register_answer_leakage():
    cases = [case for case in all_cases() if case["category"] == "followup"]
    if not cases:
        return  # followup 题在语料变更后可能退休，此时跳过而非失败
    assert all(case["history"] for case in cases)
    for case in cases:
        input_text = case["question"] + " ".join(message["text"] for message in case["history"])
        for term in ["FS_SEL", "GYRO_CONFIG"]:
            if term not in input_text:
                assert term not in case["retrieval_query"]


def test_tier_policy_bounds_are_enforced():
    data = load_dataset().model_dump()
    data["tier_policy"]["simple"] = [0.5, 0.6]  # 破坏五档配比约束
    with pytest.raises(ValidationError): Dataset.model_validate(data)


def test_formal_evaluation_rejects_unreviewed_or_retired_cases():
    from embkb.eval.rag_regression import evaluation_cases
    dataset = load_dataset()
    assert len(evaluation_cases(dataset)) == len(dataset.cases)  # 评测跑全量题库
    dataset.cases[0].review_status = "pending"
    with pytest.raises(ValueError, match="已复核"):
        evaluation_cases(dataset)
    dataset.cases[0].review_status = "retired"
    with pytest.raises(ValueError, match="已复核"):
        evaluation_cases(dataset)


@pytest.mark.parametrize("rows", [[], [{"id":"failed","error":"timeout"}]])
def test_calibration_cannot_pass_without_successful_measurements(rows, capsys):
    from embkb.eval.grading_calibration import report
    assert not report(rows, [], [])
    output = capsys.readouterr().out
    assert "没有成功评测的可答题" in output
    assert "0.0% > 10.0%" not in output


@pytest.mark.parametrize("change", ["corpus", "implementation", "missing_query", "missing_method"])
def test_frozen_candidates_cannot_be_replayed_against_different_inputs(change):
    import hashlib
    from embkb.eval.showcase import validate_pool
    case = {"id":"test", "question":"原问题"}
    key = hashlib.sha256(case["question"].encode("utf-8")).hexdigest()
    pool = {"corpus_fingerprint":"corpus", "provenance":{"fingerprint":"implementation"}, "queries":{key:{"methods":{"hybrid":{"hits":[]}}}}}
    validate_pool(pool, [case], ["hybrid"], "corpus", "implementation")
    if change == "corpus": pool["corpus_fingerprint"] = "changed"
    elif change == "implementation": pool["provenance"]["fingerprint"] = "changed"
    elif change == "missing_query": pool["queries"] = {}
    else: pool["queries"][key]["methods"] = {}
    with pytest.raises(ValueError):
        validate_pool(pool, [case], ["hybrid"], "corpus", "implementation")


def test_resume_only_retries_execution_errors_and_keeps_quality_failures():
    from embkb.eval.rag_regression import reusable_rows
    identity = {"dataset_fingerprint":"data","corpus_fingerprint":"corpus","judge_type":"model_assisted",
                "pipeline":{"selection":"test"},"pipeline_provenance":{"fingerprint":"code"}}
    failed = {"id":"quality_failed","quality_pass":False}
    previous = {**identity,"rows":[failed,{"id":"execution_failed","error":"403"}]}
    cases = [{"id":"quality_failed"},{"id":"execution_failed"}]
    assert reusable_rows(previous, identity, cases) == {"quality_failed":failed}
    changed = {**identity,"pipeline_provenance":{"fingerprint":"different_code"}}
    with pytest.raises(ValueError, match="身份不同"):
        reusable_rows(previous, changed, cases)


def test_failed_judge_can_resume_without_regenerating_the_answer(monkeypatch):
    import asyncio
    from embkb.eval import rag_regression
    async def judge(case,result):
        assert result["answer"] == "original answer"
        assert result["actual_context"] == "original context"
        return {"behavior_matches":True,"answer_correct":True,"grounded":True,"citation_supported":True,"reason":"ok"}
    monkeypatch.setattr(rag_regression,"judge_answer",judge)
    row = {"id":"test","answer":"original answer","actual_verdict":"answer","actual_context":"original context","judge_error":"402"}
    result = asyncio.run(rag_regression.rejudge({},row))
    assert result["answer"] == row["answer"] and result["quality_pass"]
    assert "judge_error" not in result


def test_provider_balance_failure_stops_unattempted_evaluation_calls(monkeypatch,tmp_path):
    import asyncio
    import sys
    from embkb.eval import rag_regression
    calls = []
    async def fail(case,*args):
        calls.append(case["id"])
        return {"id":case["id"],"question":case["question"],"error":"balance","upstream_status":402}
    output = tmp_path / "stopped.json"
    monkeypatch.setattr(rag_regression,"run_case",fail)
    monkeypatch.setattr(sys,"argv",["eval","--concurrency","1","--output",str(output)])
    with pytest.raises(SystemExit): asyncio.run(rag_regression.main())
    report = json.loads(output.read_text(encoding="utf-8"))
    assert len(calls)==1 and report["summary"]["completed"]==1
    assert report["summary"]["unattempted"]==len(all_cases())-1
