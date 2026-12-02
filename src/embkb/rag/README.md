# 知识库问答链路

组织一般问答、复杂检索、澄清、拒答和 STM32F103C8T6 CAN 专题回答。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明知识库问答子包 |
| [`agentic_rag.py`](agentic_rag.py) | 用 LangGraph 编排复杂问题的补充检索、联网和生成 |
| [`can_diagnostics.py`](can_diagnostics.py) | 按 HAL 配置和实际观测推导 CAN 收帧排查步骤 |
| [`evidence.py`](evidence.py) | 按字符预算打包证据并为实际入模片段登记引用 |
| [`grading.py`](grading.py) | 识别澄清需求和复杂度，按检索结果评定证据 |
| [`rag.py`](rag.py) | 编排问答入口、追问改写、路线选择和流式事件 |
| [`stm32_can.py`](stm32_can.py) | 组织版本化 CAN 手册片段并选择专题问答路径 |
| [`stm32_chip.py`](stm32_chip.py) | 查询芯片资料、寄存器位域和勘误并生成引用 |
