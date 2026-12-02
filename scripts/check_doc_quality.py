"""入库前的内容体检：判断一份文档是「讲原理的正文」还是「API 清单 / 目录噪声 / 太薄」。

在把任何文件放进语料库之前先跑一遍，看数字再做决定。

用法（项目根目录）：
    .venv/Scripts/python.exe scripts/check_doc_quality.py <文件或目录> [...]
"""

import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# C 函数原型行：返回类型/函数名(参数) 结尾
_PROTO = re.compile(r"^\s*(?:[A-Za-z_][\w\s\*]*\s+)?[A-Za-z_]\w*\s*\([^;{}]*\)\s*;?\s*$")
# 参数/返回值注释行（乐鑫、ST 等文档的 API 段落特征）
_ANNOT = re.compile(r"^\s*(参数|返回|返回值|入参|出参|注意|备注|Attention|Parameters?|Returns?)\s*[:：]")
# 中文正文段落：连续 20 字以上且含汉字
_PROSE = re.compile(r"[\u4e00-\u9fff][^\n]{18,}")
# 目录点线
_DOTS = re.compile(r"[.·…．]{6,}")


def load_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        import pymupdf

        with pymupdf.open(path) as document:
            return "\n".join(page.get_text() for page in document)
    return path.read_text(encoding="utf-8", errors="ignore")


def inspect(path: Path) -> dict:
    text = load_text(path)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return {"name": path.name, "empty": True}

    total = len(lines)
    proto = sum(1 for line in lines if _PROTO.match(line) and len(line) < 160)
    annot = sum(1 for line in lines if _ANNOT.match(line))
    dots = sum(1 for line in lines if _DOTS.search(line))
    prose = sum(1 for line in lines if _PROSE.search(line))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    letters = len(re.findall(r"[A-Za-z]", text))
    chars = len(text)

    api_ratio = (proto + annot) / total
    prose_ratio = prose / total
    cjk_ratio = cjk / max(1, cjk + letters)
    avg_line = chars / total

    # 判据顺序即优先级：先排除「不是中文」「是 API 清单」「是目录」，最后才看好坏。
    # PDF 抽出来的行普遍短，prose_ratio 只作辅助，不作硬门槛。
    if chars < 3000:
        verdict = "太薄，不值当"
    elif cjk_ratio < 0.20:
        verdict = "非中文正文（英文 API / 说明书）"
    elif api_ratio > 0.25:
        verdict = "API 清单（不是知识）"
    elif dots / total > 0.08:
        verdict = "目录噪声"
    elif avg_line < 12 and prose_ratio < 0.10:
        verdict = "碎片行，疑似表格/清单"
    else:
        verdict = "知识型正文 ✓"

    return {
        "name": path.name,
        "chars": chars,
        "cjk_ratio": cjk_ratio,
        "api_ratio": api_ratio,
        "prose_ratio": prose_ratio,
        "avg_line": avg_line,
        "dots_ratio": dots / total,
        "verdict": verdict,
    }


def main() -> None:
    targets: list[Path] = []
    for arg in sys.argv[1:]:
        path = Path(arg)
        if path.is_dir():
            targets.extend(p for p in sorted(path.rglob("*")) if p.is_file() and p.suffix.lower() in {".pdf", ".md", ".txt", ".html"})
        elif path.exists():
            targets.append(path)
        else:
            print(f"不存在：{arg}")
    if not targets:
        print("用法：check_doc_quality.py <文件或目录> [...]")
        return

    print(f"{'判定':22s} {'字数':>8s} {'中文':>6s} {'API行':>6s} {'正文段':>6s}  文件")
    for path in targets:
        try:
            info = inspect(path)
        except Exception as exc:
            print(f"{'读取失败':22s} {'':>8s} {'':>6s} {'':>6s} {'':>6s}  {path.name} ({exc})")
            continue
        if info.get("empty"):
            print(f"{'空文件':22s} {'':>8s} {'':>6s} {'':>6s} {'':>6s}  {path.name}")
            continue
        print(
            f"{info['verdict']:22s} {info['chars']:8,d} {info['cjk_ratio']:6.0%} "
            f"{info['api_ratio']:6.0%} {info['prose_ratio']:6.0%}  {path.name}"
        )


if __name__ == "__main__":
    main()
