# 后台索引任务

从 SQLite 认领上传任务，运行解析与索引写入，由 API 进程管理 worker 生命周期。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明索引后台任务子包 |
| [`indexing.py`](indexing.py) | 认领上传任务，执行解析或视觉识别、向量化和入库 |
| [`supervisor.py`](supervisor.py) | 管理索引 worker 子进程的启停和存活检测 |
