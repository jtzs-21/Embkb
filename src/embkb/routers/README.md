# HTTP 接口

接收并校验 HTTP 请求，调用后端能力，再返回 JSON 或 SSE。接口路径以运行时的 `/docs` 为准。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明 FastAPI 路由子包 |
| [`agent.py`](agent.py) | 暴露本地 Agent 的流式对话 API |
| [`chat.py`](chat.py) | 提供普通对话、Dify 对话与会话历史 API |
| [`experiments.py`](experiments.py) | 提供 RAG 实验题目列表、对照结果与事实覆盖判分 API |
| [`impact.py`](impact.py) | 提供文档版本比较、影响清单与候选文件重测 API |
| [`rag.py`](rag.py) | 提供知识库问答、文档管理、检索调试和 CAN API |
| [`streaming.py`](streaming.py) | 将内部事件编码为 SSE 并负责收尾和资源释放 |
| [`tools.py`](tools.py) | 提供带 API Key 鉴权的外部知识检索工具 |
