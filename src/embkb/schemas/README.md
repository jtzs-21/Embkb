# 接口模型

使用 Pydantic 定义请求与响应契约。修改模型时同步检查路由、前端类型和回归用例。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明请求与响应模型子包 |
| [`agent.py`](agent.py) | 定义 Agent 对话的消息与会话 ID |
| [`can_timing.py`](can_timing.py) | 约束位时序请求并描述候选配置和手册引用 |
| [`chat.py`](chat.py) | 定义对话、会话 ID、会话历史和回放响应结构 |
| [`rag.py`](rag.py) | 定义问答、上传、索引任务、文档和引用响应 |
| [`tools.py`](tools.py) | 定义对外检索工具请求和片段响应 |
