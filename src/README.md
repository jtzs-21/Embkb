# Python 源码

后端使用 src 布局。安装后应用模块通过 `embkb` 导入，仓库根的 `main.py` 是开发启动入口。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`embkb/`](embkb/README.md) | 从 `api.py` 进入 FastAPI，接口和结构化模型由 `routers` 与 `schemas` 定义，实际问答、检索与入库由对应子包实现。 |
