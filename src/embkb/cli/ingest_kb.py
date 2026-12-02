"""批量入库脚本：把 data/embedded_kb/<方向>/ 下的文档解析→切分→向量化后存入 Milvus，内容哈希去重、同名跳过、source 用相对路径、无文本跳过；用法（项目根目录）：.venv/Scripts/python.exe -m embkb.cli.ingest_kb。"""

import hashlib
import sys

sys.stdout.reconfigure(encoding="utf-8")

from embkb.core.paths import PROJECT_ROOT
from embkb.documents import document_store
from embkb.documents.document import load_document_chunks
from embkb.retrieval import vectorstore

KB_DIR = PROJECT_ROOT / "data" / "embedded_kb"

# 与后端 upload 端点一致的支持格式
SUPPORTED_EXT = {
    ".pdf", ".txt", ".md", ".log", ".csv",
    ".html", ".htm", ".docx", ".xlsx", ".pptx",
}


def main() -> None:
    total_ok = 0
    total_skip = 0
    total_dup = 0
    total_name_dup = 0

    for doc_path in sorted(KB_DIR.rglob("*")):
        if not doc_path.is_file():
            continue
        if doc_path.suffix.lower() not in SUPPORTED_EXT:
            continue

        source = str(doc_path.relative_to(KB_DIR)).replace("\\", "/")
        file_bytes = doc_path.read_bytes()

        content_hash = hashlib.sha256(file_bytes).hexdigest()
        if document_store.find_by_hash(content_hash):
            print(f"跳过(已存在): {source}")
            total_dup += 1
            continue

        # 同名冲突跳过：chunk id 的 doc_key 只由文件名算，同名文件会撞父块表主键让脚本带 IntegrityError 中断。
        if document_store.find_by_basename(doc_path.name):
            print(f"跳过(与库中已有文档同名): {source} —— 要更新请先在文档库删掉旧的")
            total_name_dup += 1
            continue

        try:
            chunks = load_document_chunks(file_bytes, doc_path.name)
        except Exception as e:
            print(f"跳过(解析失败): {source} —— {e}")
            total_skip += 1
            continue

        if not chunks:
            print(f"跳过(无文本，需多模态): {source}")
            total_skip += 1
            continue

        n = vectorstore.insert_chunks(chunks, source, content_hash=content_hash)
        print(f"✅ {source} → {n} 叶块")
        total_ok += 1

    print(
        f"\n完成：入库 {total_ok}，已存在跳过 {total_dup}，"
        f"同名冲突跳过 {total_name_dup}，无文本跳过 {total_skip}"
    )


if __name__ == "__main__":
    main()
