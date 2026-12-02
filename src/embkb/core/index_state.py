"""一份原子指针绑定向量集合和父块数据库，进程启动后固定该版本。"""

from dataclasses import dataclass
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from embkb.core.paths import DATA_DIR


class StaleIndexError(RuntimeError):
    pass


@dataclass(frozen=True)
class IndexBinding:
    generation: str
    sqlite_path: Path
    collection: str | None = None
    database: str | None = None
    embedding_profile: dict | None = None
    schema_version: int = 1


def load_binding(root: Path) -> IndexBinding:
    pointer = root / "active_index.json"
    if not pointer.exists():
        return IndexBinding("legacy", root / "knowledge.db")
    data = json.loads(pointer.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", data["generation"]):
        raise ValueError("非法索引版本标识")
    relative = Path(data["sqlite"])
    path = (root / relative).resolve()
    if relative.is_absolute() or not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("索引指针的SQLite路径无效或越界")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", data["collection"]):
        raise ValueError("非法索引集合名")
    return IndexBinding(data["generation"],path,data["collection"],data["database"],data["embedding_profile"],data.get("schema_version",1))


@lru_cache(maxsize=1)
def active_binding() -> IndexBinding:
    """只加载一次，避免运行中的请求混用切换前后的两套数据。"""
    return load_binding(DATA_DIR)


def embedding_profile(model: str, dimension: int, provider: str) -> dict:
    return {"model":model,"dimension":dimension,"provider_sha256":hashlib.sha256(provider.encode()).hexdigest()}


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True,exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump(data,stream,ensure_ascii=False,indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(10):
            try:
                os.replace(temporary,path)
                break
            except PermissionError:
                if attempt == 9: raise
                time.sleep(min(0.02 * 2**attempt,0.25))
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def build_lock(directory: Path):
    """内核文件锁自动随进程退出释放，避免两个重建器同时写同一候选。"""
    with (directory / ".build.lock").open("a+b") as stream:
        stream.seek(0,2)
        if not stream.tell(): stream.write(b"0"); stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("该索引已有构建进程运行") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
