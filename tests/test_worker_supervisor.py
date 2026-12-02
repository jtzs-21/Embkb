"""worker 监护器的单元测试：进程存活判定 + 子进程启停。

不碰真 worker、不碰数据库——用 `python -c sleep` 当替身，测的是「起得来、停得掉、不重复起」。
"""

import os
import subprocess
import sys

from embkb.workers.supervisor import (
    WorkerSupervisor,
    autostart_allowed,
    ensure_index_worker,
    pid_alive,
)

SLEEPER = [sys.executable, "-c", "import time; time.sleep(30)"]


def test_pid_alive_true_for_self():
    assert pid_alive(os.getpid()) is True


def test_pid_alive_false_for_dead_process():
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait()
    assert pid_alive(finished.pid) is False
    # pid 0 / 负数不是合法进程号，直接判死
    assert pid_alive(0) is False
    assert pid_alive(-1) is False


def test_supervisor_starts_once_and_stops():
    supervisor = WorkerSupervisor(command=SLEEPER, name="test-worker")
    assert supervisor.start() is True
    pid = supervisor.pid
    assert pid and supervisor.running
    assert supervisor.status() == {"running": True, "pid": pid}

    # 已经在跑就不再起第二个
    assert supervisor.start() is False

    supervisor.stop()
    assert supervisor.running is False
    assert pid_alive(pid) is False


def test_worker_not_autostarted_under_pytest():
    """测试里绝不拉子进程：否则会往真实 Milvus 里写、还拖慢每个用例。"""
    assert "pytest" in sys.modules
    assert autostart_allowed() is False
    assert ensure_index_worker() is False
