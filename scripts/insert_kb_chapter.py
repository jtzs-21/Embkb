#!/usr/bin/env python3
"""把一段新章节插入到指定知识文档的 "# 第 1 章" 之前（保持第 0 章概念导引在前）。

用法：
    python scripts/insert_kb_chapter.py <目标md> <章节md>
"""
import sys
from pathlib import Path

MARKER_CANDIDATES = ("\n# 第 1 章", "\n# 第1章")


def main() -> int:
    target = Path(sys.argv[1])
    chapter = Path(sys.argv[2])
    text = target.read_text(encoding="utf-8")
    insert = chapter.read_text(encoding="utf-8").strip("\n")

    if insert.splitlines()[0] in text:
        print(f"[skip] 已存在：{insert.splitlines()[0]}")
        return 0

    for marker in MARKER_CANDIDATES:
        idx = text.find(marker)
        if idx != -1:
            new = text[: idx + 1] + insert + "\n\n---\n" + text[idx + 1 :]
            target.write_text(new, encoding="utf-8")
            print(f"[ok] 插入 {len(insert)} 字符 到 {target.name}")
            return 0

    print(f"[fail] 未找到插入点：{target}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
