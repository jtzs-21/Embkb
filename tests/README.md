# 后端自动化测试

pytest 回归覆盖接口、问答、入库、评测和 CAN 工具。临时数据由 `conftest.py` 配置。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`conftest.py`](conftest.py) | 为测试设置独立配置并隔离真实依赖和后台进程 |
| [`test_api_pipeline.py`](test_api_pipeline.py) | 核对公开问答接口、流式内容和回放历史的一致性 |
| [`test_app.py`](test_app.py) | 验证应用错误格式、请求校验、上传类型与重复冲突 |
| [`test_can_diagnostics.py`](test_can_diagnostics.py) | 验证诊断规则区分初始化配置和实测数据 |
| [`test_can_timing.py`](test_can_timing.py) | 核对 CAN 位时序、边界值与枚举算法精度 |
| [`test_chunk_quality_gate.py`](test_chunk_quality_gate.py) | 验证解析清洗、标题路径、去重和质量门槛 |
| [`test_dify_think_strip.py`](test_dify_think_strip.py) | 检查推理标签跨流式分片时的过滤行为 |
| [`test_document_extraction.py`](test_document_extraction.py) | 检查 PDF 阅读顺序、扫描页识别、加密错误与页码 |
| [`test_document_impact.py`](test_document_impact.py) | 验证插页对齐、历史引用关联与候选文档重测 |
| [`test_evaluation_dataset.py`](test_evaluation_dataset.py) | 验证题集契约、语料指纹及来源和证据判分 |
| [`test_grading.py`](test_grading.py) | 检查缺证据、弱证据和不同路线的回答或拒答决策 |
| [`test_index_versions.py`](test_index_versions.py) | 覆盖候选索引激活、回滚、失效快照与越界保护 |
| [`test_indexing_lifecycle.py`](test_indexing_lifecycle.py) | 覆盖写入一致性、异常清理及版本切换后的陈旧写入 |
| [`test_memory.py`](test_memory.py) | 检查进程内与 Redis 会话后端的读取、裁剪、删除和过期 |
| [`test_performance_contracts.py`](test_performance_contracts.py) | 验证嵌入缓存、检索 RPC、较长证据读取和视觉客户端复用 |
| [`test_pipeline_lifecycle.py`](test_pipeline_lifecycle.py) | 验证复杂问答的补检索、流式收尾、取消和仅本地模式 |
| [`test_rag_experiments.py`](test_rag_experiments.py) | 核对 A/B 比较固定公共输入及如实反馈判分状态 |
| [`test_rerank_cache.py`](test_rerank_cache.py) | 验证重排缓存复用以及异常排名负载的处理 |
| [`test_retrieval_diversity.py`](test_retrieval_diversity.py) | 核对来源多样性限额、回填和重排后的顺序 |
| [`test_runtime_limits.py`](test_runtime_limits.py) | 检查会话串行、请求超时、取消清理和模型调用计数 |
| [`test_stm32_can_scope.py`](test_stm32_can_scope.py) | 验证专题路由、手册页引用、位时序和多轮证据回放 |
| [`test_stream_and_evidence.py`](test_stream_and_evidence.py) | 检查流式重试、失败处理、证据预算与引用编号 |
| [`test_worker_supervisor.py`](test_worker_supervisor.py) | 验证索引 worker 的单实例启动、关闭和进程状态 |
