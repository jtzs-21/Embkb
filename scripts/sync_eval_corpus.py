"""语料变更后同步评测母集：剔除指向已删文档的 qrels，重算语料指纹，重建兼容视图。

只改 evaluation/dataset.json 与 evaluation/corpus_manifest.json；旧版本先备份到 evaluation/legacy/<标签>/。

用法（项目根目录）：
    .venv/Scripts/python.exe scripts/sync_eval_corpus.py --label v2.1_corpus_cleanup --dry-run
    .venv/Scripts/python.exe scripts/sync_eval_corpus.py --label v2.1_corpus_cleanup --apply
"""

import argparse
import hashlib
import json
import shutil
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data" / "embedded_kb"
EVAL = ROOT / "evaluation"
DATASET = EVAL / "dataset.json"
MANIFEST = EVAL / "corpus_manifest.json"


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def build_corpus_manifest() -> dict:
    documents = []
    for path in sorted(KB.rglob("*")):
        if path.is_file():
            content = path.read_bytes()
            documents.append(
                {
                    "doc_id": path.relative_to(KB).as_posix(),
                    "bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
            )
    return {"schema_version": 1, "documents": documents, "fingerprint": fingerprint(documents)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    live = {p.relative_to(KB).as_posix() for p in KB.rglob("*") if p.is_file()}

    retired_cases, kept_cases, touched_qrels = [], [], 0
    for case in dataset["cases"]:
        qrels = case.get("qrels") or []
        core = case.get("core_doc_ids") or []
        hit = [q["doc_id"] for q in qrels if q["doc_id"] not in live]
        hit += [d for d in core if d not in live]
        if hit:
            # 原文已移出语料：证据锚点跟着失效，整题退役留档（模型里有 retired 状态，不物理删除）
            touched_qrels += len(qrels)
            case["review_status"] = "retired"
            case["review_note"] = (
                (case.get("review_note") or "")
                + f"；{date.today().isoformat()} 语料清洗，引用的 {len(set(hit))} 份文档已移出"
            ).lstrip("；")
            case["qrels"] = []
            case["core_doc_ids"] = []
            retired_cases.append(case["id"])
        else:
            kept_cases.append(case["id"])

    retired = set(retired_cases)
    for name, ids in (dataset.get("suites") or {}).items():
        if name == "legacy_all":
            continue  # 历史套件保留退役题，便于回看旧基线
        dataset["suites"][name] = [i for i in ids if i not in retired]

    manifest = build_corpus_manifest()
    dataset["corpus_fingerprint"] = manifest["fingerprint"]
    dataset["dataset_version"] = "2.2.0"
    dataset["created_at"] = date.today().isoformat()

    print(f"语料 {len(live)} 份，指纹 {manifest['fingerprint'][:12]}…")
    print(f"退役 {len(retired)} 道题（涉及 qrels {touched_qrels} 条），保留可答题 {len(kept_cases)} 道")
    if retired:
        for cid in sorted(retired):
            print("   -", cid)
    print("套件：" + ", ".join(f"{k}:{len(v)}" for k, v in (dataset.get("suites") or {}).items()))

    if not args.apply:
        print("\n[演练] 未写入。")
        return

    backup = EVAL / "legacy" / args.label
    backup.mkdir(parents=True, exist_ok=True)
    for path in (DATASET, MANIFEST):
        shutil.copy2(path, backup / path.name)
    DATASET.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入；旧版备份在 {backup.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
