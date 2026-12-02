# Dify 集成

给 Dify 提供可导入的知识检索工具定义。调用服务时需要配置项目的 `TOOL_API_KEY`，并把同一个值作为 `X-API-Key` 发送。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`openapi_kb_search.yaml`](openapi_kb_search.yaml) | 声明 Dify 可导入的知识检索端点、鉴权头和字段 |
