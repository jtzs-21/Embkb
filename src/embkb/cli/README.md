# 命令行运维

从仓库根目录使用 `python -m embkb.cli.<模块>`。首次导入用 `ingest_kb`，已有索引的版本操作用 `index_versions`。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明命令行工具子包 |
| [`index_versions.py`](index_versions.py) | 生成、核验、激活和回滚 Milvus 与 SQLite 候选索引 |
| [`ingest_kb.py`](ingest_kb.py) | 递归导入内置语料，按内容哈希去重并保留相对来源路径 |
