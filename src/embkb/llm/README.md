# 模型接入与会话

接入对话模型与 Dify 服务，管理结构化模型调用、对话上下文及写入。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明模型服务与会话子包 |
| [`client.py`](client.py) | 构造对话模型，统一调用、结构化输出和流式重试 |
| [`dify_client.py`](dify_client.py) | 将 Dify 对话工作流事件转换为前端流式帧 |
| [`memory.py`](memory.py) | 选择 Redis 或进程内会话后端并统一写入对话轮次 |
