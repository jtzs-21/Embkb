"""索引 worker：把上传的文件解析、切分、向量化、入库（`python -m embkb.workers.indexing` 启动，`--once` 处理完即退）。"""

import argparse
import os
import signal
import sys
import time
import threading
from pathlib import Path

from embkb.core.paths import UPLOAD_STAGING_DIR
from embkb.documents import document_store
from embkb.documents.document import load_document_chunks
from embkb.retrieval import vectorstore
from embkb.workers.supervisor import PARENT_PID_ENV, pid_alive

POLL_INTERVAL_SECONDS = 1.0

PARENT_CHECK_SECONDS = 2.0

# Windows 使用 SIGBREAK 通知独立进程组完成任务后退出。
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGBREAK")

_running = True


def _handle_stop(signum, _frame):
    """收到终止信号：跑完手上这一个任务再退，不要半路撂挑子。"""
    global _running
    _running = False
    print(f"\n收到信号 {signum}，当前任务做完后退出…", flush=True)


def _process(job: dict) -> int:
    """处理一个任务，返回入库的叶块数。抛异常表示失败。"""
    path = Path(job["stored_path"])

    # 二次去重：从建任务到真正入库之间同一内容可能已从别的途径进库（重复上传、CLI 全量入库），不查会重复入库。
    existing = document_store.find_by_hash(job["content_hash"])
    if existing:
        print(f"  跳过：内容已入库（{existing['filename']}）", flush=True)
        return existing["chunk_count"]

    if not path.is_file():
        raise FileNotFoundError(f"暂存文件不见了：{path}")
    file_bytes = path.read_bytes()

    # 同名再兜一次：接口那道检查有并发窗口，这里把 IntegrityError 换成看得懂的报错。
    conflict = document_store.find_by_basename(job["filename"])
    if conflict:
        raise ValueError(
            f"已存在同名文档「{conflict['filename']}」（内容不同），改名后重新上传"
        )

    chunks = load_document_chunks(
        file_bytes,
        job["filename"],
        force_multimodal=(job["doc_type"] == "image"),
    )
    if not chunks:
        raise ValueError("文档中没有提取到文本内容")

    count = vectorstore.insert_chunks(chunks, job["filename"], content_hash=job["content_hash"])
    return count


def _cleanup_staging(job: dict) -> None:
    """删掉暂存文件。删不掉不算失败——文件留着顶多占点磁盘。"""
    try:
        Path(job["stored_path"]).unlink(missing_ok=True)
    except OSError as exc:
        print(f"  警告：暂存文件删除失败 {job['stored_path']}（{exc}）", flush=True)


def run_once() -> bool:
    """认领并处理一个任务。返回是否真的做了事。"""
    job = document_store.claim_next_job()
    if job is None:
        return False

    print(f"[{job['id']}] 开始：{job['filename']}", flush=True)
    t0 = time.time()
    stopped = threading.Event()

    def heartbeat():
        while not stopped.wait(document_store.LEASE_SECONDS / 3):
            if not document_store.renew_job(job["id"], job["owner"]):
                return

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        count = _process(job)
        if not document_store.finish_job(job["id"], count, job["owner"]):
            raise RuntimeError("任务租约已失效，未更新完成状态")
        print(f"[{job['id']}] 完成：{count} 叶块，用时 {time.time() - t0:.1f}s", flush=True)
        _cleanup_staging(job)
    except Exception as exc:
        # 失败要记清楚原因，并保留暂存文件——留着还能人工重试。
        document_store.fail_job(job["id"], f"{type(exc).__name__}: {exc}", job["owner"])
        print(f"[{job['id']}] 失败：{type(exc).__name__}: {exc}", flush=True)
    finally:
        stopped.set()
        thread.join(timeout=5)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="索引 worker")
    parser.add_argument("--once", action="store_true", help="处理完当前任务就退出")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

    UPLOAD_STAGING_DIR.mkdir(parents=True, exist_ok=True)

    # 上次被强杀时认领中的任务会永远卡在 running，启动时退回 pending 让它重新可被认领。
    requeued = document_store.requeue_stale_jobs()
    if requeued:
        print(f"把 {requeued} 个卡在 running 的任务退回待处理", flush=True)

    print("索引 worker 已启动，等待任务…", flush=True)
    for signame in STOP_SIGNALS:
        sig = getattr(signal, signame, None)
        if sig is None:
            continue  # 该平台没有这个信号（如 POSIX 无 SIGBREAK）
        try:
            signal.signal(sig, _handle_stop)
        except (ValueError, OSError):
            pass  # 不在主线程/不支持时忽略：退出还有租约兜底

    # 由 API 启动的 worker 在父进程退出后自行停止。
    parent_pid = int(os.environ.get(PARENT_PID_ENV, "0") or 0)
    parent_check_at = time.monotonic() + PARENT_CHECK_SECONDS

    recover_at = time.monotonic() + document_store.LEASE_SECONDS / 2
    while _running:
        if parent_pid and time.monotonic() >= parent_check_at:
            parent_check_at = time.monotonic() + PARENT_CHECK_SECONDS
            if not pid_alive(parent_pid):
                print("父进程已退出，worker 随之退出", flush=True)
                break
        if time.monotonic() >= recover_at:
            document_store.requeue_stale_jobs()
            recover_at = time.monotonic() + document_store.LEASE_SECONDS / 2
        did_work = run_once()
        if not did_work:
            if args.once:
                break
            time.sleep(POLL_INTERVAL_SECONDS)

    print("索引 worker 已退出", flush=True)


if __name__ == "__main__":
    main()
