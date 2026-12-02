# 检索与重排

统一接入 Milvus 稠密与 BM25 检索，向问答和评测提供融合结果、排序及跟踪信息。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明检索实现子包 |
| [`embedding.py`](embedding.py) | 按应用配置创建检索与入库共用的向量客户端 |
| [`hyde.py`](hyde.py) | 生成假设文档供向量检索使用 |
| [`pipeline.py`](pipeline.py) | 提供统一的异步检索入口并选择查询增强策略 |
| [`query_transform.py`](query_transform.py) | 从自然语言问题提炼技术术语与检索词 |
| [`reranker.py`](reranker.py) | 将应用的百炼配置传入重排实现 |
| [`stepback.py`](stepback.py) | 生成上位问题并与原问题组合检索 |
| [`vectorstore.py`](vectorstore.py) | 实现 Milvus 双路召回、RRF 融合、父块合并及重排 |
