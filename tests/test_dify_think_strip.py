"""`_ThinkStripper` 的单元测试：有状态跨帧剥离 <think>，重点钉标签被分包切开与字面量尖括号。"""

import pytest

from embkb.llm.dify_client import _ThinkStripper


def strip(chunks: list[str]) -> str:
    s = _ThinkStripper()
    return "".join(s.feed(c) for c in chunks) + s.flush()


@pytest.mark.parametrize(
    "name,chunks,want",
    [
        ("块在最前", ["<think>", "推理", "</think>", "答案"], "答案"),
        ("块在中间", ["开头", "<think>想</think>", "结尾"], "开头结尾"),
        ("两个块", ["<think>a</think>", "答案", "<think>b</think>", "尾巴"], "答案尾巴"),
        ("没有块", ["就是一", "段普通", "文字"], "就是一段普通文字"),
        # 这一条是流式的常态：标签被网络分包切开
        ("开标签被切两半", ["<thi", "nk>推理</thi", "nk>答案"], "答案"),
        ("闭标签被切两半", ["<think>推理</thi", "nk>答案"], "答案"),
        # 未闭合：整段都是推理，一个字都不该出去
        ("未闭合整段丢弃", ["<think>没闭合的推理"], ""),
        # 结尾只剩半个开标签：流到这儿就结束说明它压根不是标签，要放出去（扣着等于吞掉用户内容）。
        ("结尾半个标签要放行", ["答案<thi"], "答案<thi"),
        # 正文里的数学比较不该被当成标签
        ("字面量尖括号", ["a < b 且 c > d"], "a < b 且 c > d"),
        ("空输入", [], ""),
    ],
)
def test_think_stripper(name, chunks, want):
    assert strip(chunks) == want, f"{name}：{chunks}"


def test_streaming_and_whole_give_same_result():
    """逐字喂和整段喂的结果必须一样（剥离器对分帧方式敏感会在这里露出来）。"""
    text = "前言<think>这里是想的过程</think>正文第一段<think>又想了</think>正文第二段"
    assert strip(list(text)) == "前言正文第一段正文第二段"
    assert strip([text]) == "前言正文第一段正文第二段"
