"""测试使用独立知识库和进程内会话，不接触本机真实数据。"""

import os
import tempfile
from pathlib import Path

_data = tempfile.TemporaryDirectory(prefix="embkb-tests-")
os.environ["EMBKB_DATA_DIR"] = _data.name
os.environ["SESSION_MEMORY_BACKEND"] = "memory"
os.environ["DEEPSEEK_API_KEY"] = "test-placeholder"
os.environ["EMBEDDING_API_KEY"] = "test-placeholder"
os.environ["EMBEDDING_BASE_URL"] = "https://example.invalid/v1"
os.environ["TAVILY_API_KEY"] = "test-placeholder"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"


def pytest_configure(config):
    """避免 pytest 扫描 Windows 上历史临时目录的异常 ACL。"""
    if config.option.basetemp is None:
        config.option.basetemp = str(Path(_data.name) / "pytest")


def pytest_unconfigure(config):
    """关闭 SQLite 连接后释放测试目录。"""
    import sys

    module = sys.modules.get("embkb.documents.document_store")
    if module:
        module.engine.dispose()
    _data.cleanup()
