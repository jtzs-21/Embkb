# LangGraph 练习

通过小型脚本演示状态、分支、循环、会话和检索流程。生产问答入口见 [rag](../../src/embkb/rag/README.md)。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`agent_flow_practice.py`](agent_flow_practice.py) | 演示优先查知识库、条件满足时才联网的 LangGraph 流程 |
| [`agentic_rag.py`](agentic_rag.py) | 演示检索、证据判断、重试、联网和回答的教学实现 |
| [`langgraph_lesson2.py`](langgraph_lesson2.py) | 用字符串与数字处理节点演示状态在图中的传递 |
| [`langgraph_lesson3.py`](langgraph_lesson3.py) | 用成绩分流演示 LangGraph 条件边 |
| [`langgraph_lesson4.py`](langgraph_lesson4.py) | 用累加示例演示 LangGraph 循环与停止条件 |
| [`langgraph_lesson5.py`](langgraph_lesson5.py) | 用消息状态演示用户与模型消息的累计 |

部分脚本的依赖与导入路径对应当时的教学版本。
