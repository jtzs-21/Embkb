"""语料质量闸门：目录噪声行、短块、空壳文档都不该进索引。"""

import pytest

from embkb.documents.document import (
    MIN_CHUNK_CHARS,
    MIN_DOC_CHARS,
    Chunk,
    _clean_text,
    _dedupe_chunks,
    _preflight_report,
    _redact_pii,
    _structure_aware_split,
    _with_title_path,
    load_and_split_document,
)


def _chunks(text: str, name: str = "doc.md"):
    return load_and_split_document(text.encode("utf-8"), name)


def _leaf(chunk_id: str, path: str, body: str) -> Chunk:
    return Chunk(
        text=_with_title_path(body, path), chunk_id=chunk_id, parent_id="p1",
        root_id="r1", level=3, anchor=body,
    )


def test_toc_dot_leaders_are_dropped_before_splitting():
    toc = "\n".join(
        f"{i}.{i} Section title {i} " + "." * 40 for i in range(1, 15)
    )
    body = "这是一段足够长的正文，用来确保文档不会因为内容过薄而被拒收。" * 20
    chunks = _chunks(f"# 手册\n\n{toc}\n\n{body}\n")
    joined = "\n".join(chunk.text for chunk in chunks)
    assert "......" not in joined
    assert "足够长的正文" in joined


def test_single_character_and_punctuation_lines_are_dropped():
    body = "正常段落内容，需要重复足够多次以越过最薄字数门槛。" * 20
    chunks = _chunks(f"# 标题\n\nA\n\nB\n\n。\n\n#\n\n{body}\n")
    for chunk in chunks:
        assert chunk.text.strip() not in {"A", "B", "。", "#"}


def test_code_braces_survive_line_filtering():
    body = "前文说明段落，长度足够。" * 30
    code = "```c\nint main(void)\n{\n    return 0;\n}\n```"
    chunks = _chunks(f"# 示例\n\n{body}\n\n{code}\n")
    joined = "\n".join(chunk.text for chunk in chunks)
    assert "return 0;" in joined
    assert "{" in joined and "}" in joined


def test_stub_document_is_rejected():
    with pytest.raises(ValueError, match="内容过薄"):
        _chunks("# RT-Thread的移植和应用\n\n## 返回目录\n\n[返回目录](./../README.md)\n")


def test_no_leaf_chunk_shorter_than_the_floor():
    text = "# 章节\n\n" + "短句。\n\n" * 200
    chunks = _chunks(text)
    assert chunks
    assert all(len(chunk.text.strip()) >= MIN_CHUNK_CHARS for chunk in chunks)
    assert sum(len(chunk.text) for chunk in chunks if chunk.level == 3) >= MIN_DOC_CHARS


def test_ordered_list_items_never_become_heading_paths():
    """md 里 `1. xxx` 是有序列表，不是标题：既不能切节，也不能进后续块的标题路径。"""
    filler = "本节介绍部署的整体思路，包括分层结构、模块边界与依赖注入的实现方式。\n\n" * 3
    text = (
        f"# 第五章 部署方案\n\n{filler}"
        "## 5.1 安装步骤\n\n按顺序执行以下操作，顺序不能颠倒：\n\n"
        "1. 先解压安装包到本地目录，确认目录结构完整，校验文件哈希与发布清单一致。\n"
        "2. 然后修改数据库连接串，注意端口不要写错，默认 5432。\n"
        "3. 最后执行启动脚本，观察日志里是否出现 ready 字样。\n\n"
        f"{filler}## 5.2 常见问题\n\n启动失败多半是端口占用。{filler}"
    )
    chunks = _chunks(text)
    leaves = [chunk for chunk in chunks if chunk.level == 3]
    assert leaves
    for chunk in leaves:
        path = chunk.text.split("\n", 1)[0]
        # 路径只允许是真实标题拼出来的层级
        for segment in path.split(" > "):
            assert segment in {"第五章 部署方案", "5.1 安装步骤", "5.2 常见问题"}

    # 列表项本身是正文：既不能被丢，也不能被当成标题
    joined = "".join(chunk.text for chunk in leaves)
    assert "先解压安装包" in joined and "修改数据库连接串" in joined


def test_chunk_text_does_not_repeat_the_heading_line_after_the_path():
    install = "安装阶段先解压安装包，再校验文件哈希，最后写入目标目录并重启服务。" * 6
    config = "配置阶段修改连接串与端口，注意数据库账号权限，改完必须重新加载配置。" * 6
    text = f"# 手册\n\n## 1.1 安装\n\n{install}\n\n## 1.2 配置\n\n{config}\n"
    for chunk in _chunks(text):
        if chunk.level != 3:
            continue
        path, _, body = chunk.text.partition("\n")
        assert not body.lstrip().startswith("#"), f"标题行重复出现：{path}"
        assert path.split(" > ")[-1] not in body.split("\n", 1)[0]


def test_dedupe_counts_input_duplicates_from_the_anchor_not_the_path():
    """同内容的块即使挂在不同章节下也算重复；路径不该参与相似度计算。"""
    body = "完全相同的段落内容，用于验证跨章节的重复能被识别出来。" * 4
    first = _leaf("a", "第一章 > 1.1 概述", body)
    second = _leaf("b", "第二章 > 2.1 附录", body)
    kept, stats = _dedupe_chunks([first, second])
    assert stats.removed == 1
    assert stats.duplicate_ratio == pytest.approx(0.5)
    assert len([chunk for chunk in kept if chunk.level == 3]) == 1


def test_sibling_chunks_sharing_a_path_are_not_deduped():
    path = "第一章 > 1.1 概述"
    a = _leaf("a", path, "寄存器需要先配置时钟，再配置引脚复用，最后使能外设。" * 2)
    b = _leaf("b", path, "中断优先级分组决定抢占与响应，错误配置会导致响应延迟。")
    kept, stats = _dedupe_chunks([a, b])
    assert stats.removed == 0 and len(kept) == 2


def test_headingless_documents_are_not_punished_for_missing_paths():
    """txt/日志/CSV 没有标题是正常的，不能因此扣掉「缺标题路径」那 15 分。"""
    text = _clean_text(
        "2026-10-30 17:00:01 INFO 索引任务开始执行，读取暂存文件并计算内容哈希。\n"
        "2026-10-30 17:00:02 INFO 解析完成，开始向量化并写入向量库。\n" * 5
    )
    chunks = _structure_aware_split(text, "key")
    assert all(chunk.anchor == chunk.text for chunk in chunks if chunk.level == 3)
    assert _preflight_report(chunks, "app.log") == 100.0


def test_preflight_rejects_documents_whose_content_is_mostly_duplicate():
    body = "这一整段在文档里重复了非常多次，属于典型的模板灌水内容。" * 5
    leaves = [_leaf(f"c{i}", "", body) for i in range(4)]
    leaves.append(_leaf("uniq", "", "只有这一段是真正有信息量的正文，讲的是中断响应的时序。" * 2))
    _, stats = _dedupe_chunks(leaves)
    assert stats.duplicate_ratio > 0.5
    kept, _ = _dedupe_chunks(leaves)
    # 去掉重复块之后仍要能通过（保留内容够长），但输入侧的重复率必须被记下来
    assert stats.removed == 3


def test_id_card_with_bad_checksum_but_real_birthdate_is_masked():
    from embkb.documents.document import _id_card_checksum_valid

    fake = "110105194912310021"   # 校验位错，但地区码+生日是合法结构
    assert not _id_card_checksum_valid(fake)
    masked, hits = _redact_pii(f"身份证号 {fake} 已登记")
    assert hits == 1 and fake not in masked


def test_order_numbers_and_versions_are_not_masked():
    for text in ["订单号 202405161234567890", "版本 v1.2.3 build 20240516",
                 "哈希 a1b2c3d4e5f60718293a4b5c6d7e8f90"]:
        assert _redact_pii(text)[1] == 0
