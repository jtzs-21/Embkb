#!/usr/bin/env python3
"""把章节插入到知识文档指定标记之前（默认 "# 来源"）。

用法：
    python scripts/insert_before_marker.py <目标md> <章节md> [标记]
"""
import sys
from pathlib import Path


def main() -> int:
    target = Path(sys.argv[1])
    chapter = Path(sys.argv[2])
    marker = sys.argv[3] if len(sys.argv) > 3 else "# 来源"

    text = target.read_text(encoding="utf-8")
    insert = chapter.read_text(encoding="utf-8").strip("\n")
    first = insert.splitlines()[0]

    if first in text:
        print(f"[skip] 已存在：{first}")
        return 0

    idx = text.find("\n" + marker)
    if idx == -1:
        print(f"[fail] 未找到标记 {marker}：{target}")
        return 1

    text = text[: idx + 1] + insert + "\n\n---\n\n" + text[idx + 1 :]
    target.write_text(text, encoding="utf-8")
    print(f"[ok] 插入 {len(insert)} 字符 到 {target.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
