"""影子版本切换/回滚不丢写入，指针原子替换失败不破坏旧版本。"""

import json
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing

import pytest

from embkb.cli.index_versions import state_signature, switch
from embkb.core import index_state


def prepare(tmp_path):
    source = tmp_path / "knowledge.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.executescript("CREATE TABLE documents(id INTEGER PRIMARY KEY,filename TEXT); INSERT INTO documents VALUES(1,'original'); CREATE TABLE parent_chunks(id INTEGER PRIMARY KEY,text TEXT); CREATE TABLE index_jobs(id INTEGER PRIMARY KEY,status TEXT);")
    directory = tmp_path / "index_versions/next"
    directory.mkdir(parents=True)
    target = directory / "knowledge.db"
    shutil.copy2(source,target)
    manifest = {"root":str(tmp_path),"directory":str(directory),"generation":"next","source_generation":"legacy",
                "collection":"documents_v_next","source_collection":"documents","database":"test","embedding_profile":{"model":"test"},
                "status":"verified","base_signature":state_signature(source),"verified_sqlite_signature":state_signature(target)}
    return manifest,directory / "manifest.json"


def test_pair_switch_and_rollback_preserve_the_original(tmp_path):
    manifest,path = prepare(tmp_path)
    switch(path,manifest)
    binding = index_state.load_binding(tmp_path)
    assert binding.collection == "documents_v_next"
    assert binding.sqlite_path == Path(manifest["directory"])/"knowledge.db"
    switch(path,manifest,rollback=True)
    restored = index_state.load_binding(tmp_path)
    assert restored.generation == "legacy" and restored.collection == "documents"
    assert state_signature(restored.sqlite_path) == manifest["base_signature"]


def test_rollback_is_blocked_after_a_user_write(tmp_path):
    manifest,path = prepare(tmp_path)
    switch(path,manifest)
    with closing(sqlite3.connect(Path(manifest["directory"])/"knowledge.db")) as connection, connection:
        connection.execute("INSERT INTO documents VALUES(2,'new user document')")
    with pytest.raises(ValueError,match="已有写入"):
        switch(path,manifest,rollback=True)
    assert index_state.load_binding(tmp_path).generation == "next"


def test_activation_rejects_a_stale_base_snapshot(tmp_path):
    manifest,path = prepare(tmp_path)
    with closing(sqlite3.connect(tmp_path / "knowledge.db")) as connection, connection:
        connection.execute("INSERT INTO index_jobs VALUES(1,'pending')")
    with pytest.raises(ValueError,match="入库任务"):
        switch(path,manifest)
    assert not (tmp_path / "active_index.json").exists()


def test_bad_pointer_cannot_escape_the_data_directory(tmp_path):
    (tmp_path / "active_index.json").write_text(json.dumps({"generation":"bad","sqlite":"../outside.db","collection":"documents","database":"test","embedding_profile":{}}),encoding="utf-8")
    with pytest.raises(ValueError,match="路径"):
        index_state.load_binding(tmp_path)


def test_atomic_write_retries_windows_sharing_conflict(tmp_path,monkeypatch):
    path = tmp_path / "pointer.json"
    path.write_text('{"old":true}',encoding="utf-8")
    actual, calls = index_state.os.replace,[]
    def replace(source,target):
        calls.append(True)
        if len(calls)==1: raise PermissionError("sharing conflict")
        return actual(source,target)
    monkeypatch.setattr(index_state.os,"replace",replace)
    monkeypatch.setattr(index_state.time,"sleep",lambda _:None)
    index_state.atomic_json(path,{"new":True})
    assert len(calls)==2 and json.loads(path.read_text())=={"new":True}


def test_existing_process_keeps_a_pinned_pair(tmp_path,monkeypatch):
    manifest,path = prepare(tmp_path)
    monkeypatch.setattr(index_state,"DATA_DIR",tmp_path)
    index_state.active_binding.cache_clear()
    try:
        original = index_state.active_binding()
        switch(path,manifest)
        assert index_state.active_binding() is original
        assert index_state.load_binding(tmp_path).generation == "next"
    finally:
        index_state.active_binding.cache_clear()


def test_duplicate_builds_are_rejected_and_the_lock_is_reusable(tmp_path):
    with index_state.build_lock(tmp_path):
        with pytest.raises(ValueError,match="构建进程"):
            with index_state.build_lock(tmp_path): pass
    with index_state.build_lock(tmp_path): pass
