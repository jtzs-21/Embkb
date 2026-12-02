"""索引 worker 的进程监护：由 API 进程在启动时拉起 worker 子进程，不用再单开一个终端。

为什么是**子进程**而不是线程：解析 PDF、切片、调嵌入接口都是同步阻塞的活，
放进 API 进程的线程里会跟事件循环抢 GIL，一份几百页的 PDF 就能把问答拖卡。
子进程还有两个额外好处——崩了不带走 API，``Ctrl+C`` 关服务时能一起收掉。

为什么可以随便多开：任务的认领是数据库层面的原子操作 + 租约（``LEASE_SECONDS``），
两个 worker 同时跑只会有各自的队列，不会重复入库。所以「用户已经手动开了一个 worker」
和「API 又起了一个」并存是安全的，只是多一个进程空轮询。
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading

from embkb.core.paths import PROJECT_ROOT

# worker 用父进程 ID 判断何时退出。
PARENT_PID_ENV = "EMBKB_WORKER_PARENT_PID"

# 停止 worker 时先等待在途任务，再按超时强制结束。
GRACEFUL_STOP_SECONDS = 8.0


def pid_alive(pid: int) -> bool:
    """判断进程是否还活着（Windows / POSIX 都覆盖）。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # 只要查询权限，不需要 PROCESS_QUERY_INFORMATION（那个在低权限下会失败）
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            # 5 = ERROR_ACCESS_DENIED：进程存在，只是不归我们管
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 有进程，只是不归我们管
    return True


class WorkerSupervisor:
    """管一个 ``python -m embkb.workers.indexing`` 子进程的生命周期。"""

    def __init__(self, command: list[str] | None = None, name: str = "index-worker"):
        self._command = command or [sys.executable, "-m", "embkb.workers.indexing"]
        self._name = name
        self._process: subprocess.Popen | None = None
        self._stopping = False
        self._lock = threading.Lock()


    @property
    def pid(self) -> int | None:
        process = self._process
        return process.pid if process is not None and process.poll() is None else None

    @property
    def running(self) -> bool:
        return self.pid is not None

    def status(self) -> dict:
        """给 /health 用的一行读数。"""
        return {"running": self.running, "pid": self.pid}


    def start(self) -> bool:
        """拉起 worker。已经在跑就什么都不做（返回 False）。"""
        with self._lock:
            if self.running:
                return False
            self._stopping = False
            env = dict(os.environ)
            env[PARENT_PID_ENV] = str(os.getpid())
            # Windows 用独立进程组向 worker 发送 CTRL_BREAK。
            extra: dict = {}
            if os.name == "nt":
                extra["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                self._process = subprocess.Popen(
                    self._command,
                    cwd=str(PROJECT_ROOT),
                    env=env,
                    **extra,
                )
            except OSError as exc:
                print(f"[{self._name}] 启动失败：{exc}（上传的文档会一直排队等索引）", flush=True)
                self._process = None
                return False
            print(f"[{self._name}] 已随服务启动，pid={self._process.pid}", flush=True)
            threading.Thread(target=self._watch, args=(self._process,), daemon=True).start()
            return True

    def stop(self, timeout: float = GRACEFUL_STOP_SECONDS) -> None:
        """停 worker：先请它把手上的任务做完，超时才强杀。"""
        with self._lock:
            process, self._process, self._stopping = self._process, None, True
        if process is None or process.poll() is not None:
            return
        self._signal_graceful(process)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"[{self._name}] {timeout:.0f}s 内没退出，强制结束", flush=True)
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                print(f"[{self._name}] 强杀后仍未回收（pid={process.pid}）", flush=True)

    def _signal_graceful(self, process: subprocess.Popen) -> None:
        if os.name == "nt":
            try:
                process.send_signal(signal.CTRL_BREAK_EVENT)
                return
            except (OSError, ValueError):
                pass  # 独立进程组失效时退化成 terminate
        else:
            try:
                process.terminate()
                return
            except OSError:
                pass
        process.terminate()

    def _watch(self, process: subprocess.Popen) -> None:
        """等子进程结束；没在主动停却退了，就把原因喊出来。"""
        code = process.wait()
        if self._stopping:
            return
        print(
            f"[{self._name}] 意外退出（exit={code}）：之后上传的文档只会排进队列，"
            f"不会入库。请检查上面的报错。",
            flush=True,
        )


index_worker = WorkerSupervisor()


def autostart_allowed() -> bool:
    """该不该由 API 进程自己拉起 worker。

    测试里绝不允许：pytest 用的是临时库，拉起来的子进程会往真实 Milvus 里写；
    单独部署 worker 时用 ``AUTOSTART_WORKER=false`` 关掉。
    """
    if "pytest" in sys.modules:
        return False
    from embkb.config import settings  # 延迟导入：worker 子进程自己也会 import 本模块

    return settings.autostart_worker


def ensure_index_worker() -> bool:
    """worker 不在就拉起来。**任何**让任务卡在 pending 的入口（启动、上传）都该调它。"""
    if not autostart_allowed():
        return False
    return index_worker.start()
