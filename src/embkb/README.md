# Embkb 后端

从 `api.py` 进入 FastAPI，接口和结构化模型由 `routers` 与 `schemas` 定义，实际问答、检索与入库由对应子包实现。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`agents/`](agents/README.md) | 编排可调用知识库与联网工具的本地 Agent，向调用侧传递回答、步骤和引用。 |
| [`cli/`](cli/README.md) | 从仓库根目录使用 `python -m embkb.cli.<模块>`。 |
| [`core/`](core/README.md) | 提供会话、模型服务底层、索引绑定以及 CAN 计算等可复用能力。 |
| [`documents/`](documents/README.md) | 负责把上传文件转换成可检索片段，维护文档、父块和索引任务记录。 |
| [`eval/`](eval/README.md) | 校验标注与语料，计算召回和排序指标，运行问答回归、专题用例和文档变更分析。 |
| [`llm/`](llm/README.md) | 接入对话模型与 Dify 服务，管理结构化模型调用、对话上下文及写入。 |
| [`rag/`](rag/README.md) | 组织一般问答、复杂检索、澄清、拒答和 STM32F103C8T6 CAN 专题回答。 |
| [`retrieval/`](retrieval/README.md) | 统一接入 Milvus 稠密与 BM25 检索，向问答和评测提供融合结果、排序及跟踪信息。 |
| [`routers/`](routers/README.md) | 接收并校验 HTTP 请求，调用后端能力，再返回 JSON 或 SSE。 |
| [`schemas/`](schemas/README.md) | 使用 Pydantic 定义请求与响应契约。 |
| [`workers/`](workers/README.md) | 从 SQLite 认领上传任务，运行解析与索引写入，由 API 进程管理 worker 生命周期。 |

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明 embkb 包并避免在导入根包时初始化模型 |
| [`api.py`](api.py) | 组装 FastAPI、异常处理、应用生命周期与前端静态资源 |
| [`config.py`](config.py) | 从环境变量加载配置并校验启动时绑定的索引 |
