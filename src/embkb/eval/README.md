# 评测实现

校验标注与语料，计算召回和排序指标，运行问答回归、专题用例和文档变更分析。用例数据见[评测材料](../../../evaluation/README.md)。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明检索和问答评测子包 |
| [`api_smoke.py`](api_smoke.py) | 通过运行中的服务检查问答、引用、拒答与 Agent 流序 |
| [`can_cases.py`](can_cases.py) | 定义带版本、手册页和关键事实的 CAN 专题评测用例 |
| [`dataset.py`](dataset.py) | 校验评测题目、语料清单、引文及派生视图 |
| [`document_impact.py`](document_impact.py) | 比较文档版本并映射受影响的历史引用和评测题 |
| [`faithfulness.py`](faithfulness.py) | 用模型评估回答的证据忠实度与切题度 |
| [`grading_calibration.py`](grading_calibration.py) | 统计拒答门槛在题集上的误拒并输出校准结论 |
| [`grounded_answer.py`](grounded_answer.py) | 用给定证据生成可对照回答并记录首字延迟 |
| [`metrics.py`](metrics.py) | 计算文档、章节和字面证据命中及排序指标 |
| [`provenance.py`](provenance.py) | 为模型、检索配置和实现版本生成可复现的签名 |
| [`rag_regression.py`](rag_regression.py) | 通过业务链路评估回答、澄清、拒答和引用支撑 |
| [`sections.py`](sections.py) | 解析标题和正文范围以对齐章节及逐字证据 |
| [`session_smoke.py`](session_smoke.py) | 检查问答历史持久化、追问上下文和拒答记录 |
| [`showcase.py`](showcase.py) | 对照向量、BM25 和混合检索的召回指标 |
