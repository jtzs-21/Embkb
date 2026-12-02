# 学习笔记：LangGraph（6 课入门到实战）

> 日期：2026-08-08
> 定位：从「见过老师写 agent_flow.py」到「自己能看懂、修改、扩展 LangGraph 代码」
> 前置：已掌握 LangChain 基础（chain、模型、工具）
> 下一篇：Agentic RAG（明天）

---

## 目录

1. [核心心智模型](#1-核心心智模型state--node--edge)
2. [第 2 课：最小图 + API 精讲](#2-第-2-课最小图--api-精讲)
3. [第 3 课：条件分支（路由器）](#3-第-3-课条件分支路由器)
4. [第 4 课：循环（图环）](#4-第-4-课循环图环)
5. [第 5 课：状态与消息（MessagesState）](#5-第-5-课状态与消息messagesstate)
6. [第 6 课：实战拆解 agent_flow.py](#6-第-6-课实战拆解-agent_flowpy)
7. [练习与批改汇总](#7-练习与批改汇总)
8. [今天踩的坑（都验证过）](#8-今天踩的坑都验证过)
9. [还没学的高级功能（按需再补）](#9-还没学的高级功能按需再补)
10. [明天预告：Agentic RAG](#10-明天预告agentic-rag)

---

## 1. 核心心智模型：State / Node / Edge

**LangGraph 解决什么问题**：链（chain）是直线，无法表达"分支 + 循环 + 状态共享"。真实 Agent 需要这些。

**三个核心概念：**

| 概念 | 一句话 | 类比 |
|------|--------|------|
| **State（状态）** | 一张"共享黑板"，节点之间传数据 | 黑板 |
| **Node（节点）** | 图上的"工位"，干一件事 | 黑板前的工人 |
| **Edge（边）** | 工位间的"传送带"，决定下一步 | 传送带 |

**边分两种：**
- **普通边** `add_edge`：干完 A 无条件去 B
- **条件边** `add_conditional_edges`：干完 A **看黑板状态**决定去 B 还是 C

**图允许"回头"（循环）**，这是链做不到的——Agent 的"多轮检索""工具循环"本质就是图中的环。

**点外卖类比**：`[接单]→[做菜]→条件边(菜好了?)→是[打包]→完成 / 否→[继续做]↺`

---

## 2. 第 2 课：最小图 + API 精讲

### 配方四步（写任何图都是这 4 步）
```
1. 定义 State（黑板长什么样）
2. 写节点函数（收 state，返回 dict）
3. 画边（怎么连）
4. compile() 编译 + invoke() 运行
```

### API 精讲（每个函数/参数）

| 元素 | 作用 | 关键点 |
|------|------|--------|
| `from typing import TypedDict` | 定义"字典的结构" | 声明键名+类型，LangGraph 靠它知道黑板有哪些格 |
| `class DemoState(TypedDict):` | State 定义 | 字段可后续由节点填入 |
| `from langgraph.graph import StateGraph, START, END` | 核心导入 | START=入口、END=出口（特殊节点） |
| `def node(state) -> dict:` | 节点函数 | ①收一个 state ②返回 dict（**只返回自己改的字段**） |
| `graph = StateGraph(DemoState)` | 建图 | 参数是 State 类 |
| `graph.add_node("名字", 函数)` | 加节点 | 名字是字符串标签；传函数**不加括号** |
| `graph.add_edge(A, B)` | 加普通边 | 从 A 到 B |
| `graph.compile()` | 编译 | 打包成可运行对象（类似 Runnable） |
| `app.invoke({初始黑板})` | 运行 | 返回**完整最终黑板** |

### 核心机制一句话
> **节点收一个"黑板"，返回"要改的格子"，LangGraph 自动合并进黑板，然后按边送下一个节点。** 之后所有高级功能都在此基础上加。

### 演示代码（langgraph_lesson2.py）
```python
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

class DemoState(TypedDict):
    text: str
    upper: str
    length: int

def node_to_upper(state: DemoState) -> dict:
    return {"upper": state["text"].upper()}

def node_measure(state: DemoState) -> dict:
    return {"length": len(state["upper"])}

graph = StateGraph(DemoState)
graph.add_node("to_upper", node_to_upper)
graph.add_node("measure", node_measure)
graph.add_edge(START, "to_upper")
graph.add_edge("to_upper", "measure")
graph.add_edge("measure", END)
app = graph.compile()
print(app.invoke({"text": "hello langgraph"}))
# {'text': ..., 'upper': 'HELLO...', 'length': 15}
```

---

## 3. 第 3 课：条件分支（路由器）

### 唯一新 API：`add_conditional_edges`（三个参数）
```python
graph.add_conditional_edges(
    源节点名,      # ① 从这个节点出发
    路由函数,      # ② 收 state，返回一个字符串 key
    路径映射表,    # ③ {key: 要去哪个节点}
)
```

### 关键区分
- **路由函数**：不干活，只读黑板返回 key（如 `"pass"`/`"fail"`）
- **路径映射表**：`{key: 节点名}`，把 key 翻译成要去的节点
- key 和节点名**可以不一样**（`{"A": "node_excellent"}`）

### 演示（langgraph_lesson3.py，判分路由）
```python
def route_by_verdict(state) -> str:
    return state["verdict"]   # 读黑板返回 key

graph.add_conditional_edges(
    "grade", route_by_verdict,
    {"excellent": "excellent", "pass": "pass", "fail": "fail"},
)
```
运行：`score=85 → pass分支`，`score=40 → fail分支`，`score=96 → prefect分支`

---

## 4. 第 4 课：循环（图环）

**循环的本质 = 条件边指回自己**
```python
graph.add_conditional_edges(
    "increment",
    route_to_end_or_loop,
    {"end": END, "loop": "increment"},   # ← 关键：loop 指向自己！
)
```
运行过程：increment → 检查 → 不够就回到 increment，够了才去 END。

### 必须防死循环
- LangGraph 默认有 `recursion_limit`（25 步），超过抛 `GraphRecursionLimit`
- 但正确做法是自己设计退出条件 + 上限保护：
```python
def route_to_end_or_loop(state) -> str:
    if state["count"] >= state["target"] or state["count"] >= state["max_count"]:
        return "end"
    return "loop"
```

### 心智模型：计数器 → ReAct 循环
| 计数器 | 真实 ReAct Agent |
|--------|-----------------|
| increment 节点 | "调用工具"节点 |
| count 累积 | 已收集的信息累积 |
| count>=target 退出 | "信息够了"退出 |
| 条件边 | 模型决定"再调工具 or 回答" |

---

## 5. 第 5 课：状态与消息（MessagesState）

### 为什么需要
普通 State 是**覆盖式**（新值替换旧值）。但消息列表要**累积**（追加），否则每轮冲掉上一条。

### 核心概念：Reducer（归并器）
- **默认 reducer = 覆盖**：新值直接替换旧值
- **messages 字段的 reducer = 追加**：返回的新消息**接在列表后面**

### API 精讲
| 元素 | 作用 |
|------|------|
| `MessagesState` | 现成的 State 类，`messages` 字段内置"追加" reducer |
| `HumanMessage(content="...")` | 用户消息对象 |
| `AIMessage(content="...")` | AI 消息对象 |
| `m.type` / `m.content` | 消息的 类型标签 / 内容 |
| 节点返回 `{"messages": [新消息]}` | 因为 reducer 是追加，新消息接在旧的后面 |

### 自定义字段：继承 MessagesState
```python
class MyState(MessagesState):
    msg_count: int   # 自定义字段，默认覆盖式

graph = StateGraph(MyState)   # 保留 messages 追加行为 + 自定义字段
```

### 为什么重要
**多轮对话记忆**就是这么实现的——历史消息在 messages 里累积，最后整条发给模型。SessionMemory、thread_id 本质都是"让消息累积 + 跨轮保留"。

---

## 6. 第 6 课：实战拆解 agent_flow.py

### 逐段对应（真实项目代码，现在你应该全懂了）
| agent_flow.py 里的 | 对应学的 |
|-------------------|---------|
| `class AgentState(TypedDict)` | 第 2 课 State |
| `async def retrieve_kb / search_web / generate` | 第 2 课节点（+ async，因为要 await LLM） |
| `def should_search_web(state)` | 第 3 课条件边函数 |
| `graph.add_conditional_edges("retrieve_kb", should_search_web, {...})` | 第 3 课 |
| `graph.compile(checkpointer=InMemorySaver())` | checkpointer（记忆基础） |

### 两个"非框架"的约定值（业务逻辑，不是 LangGraph）
```python
NO_RESULTS = "__NO_RESULTS__"      # 知识库没查到的特殊标记
RELEVANCE_THRESHOLD = 0.5          # 相关度阈值（检索到了≠有答案）
```

### checkpointer 的关键要求
**只要用了 checkpointer，invoke 必须传 `thread_id`**：
```python
await agent.ainvoke(
    {"question": "..."},
    config={"configurable": {"thread_id": "t1"}},   # 区分"哪一轮对话"
)
```
不传会报错：`Checkpointer requires ... thread_id`。**这就是项目里 `thread_id = session_id` 的根源。**

### 整张图流程
```
START → retrieve_kb（必查知识库）
        │ 条件边 should_search_web：
        ├─ 库里有结果 → generate → END
        └─ 库里没结果 → search_web → generate → END
```

---

## 7. 练习与批改汇总

| 练习 | 做了什么 | 批改结果 |
|------|---------|---------|
| L2 | 加 `node_double` 节点 + 字段 | ✅ 输出 length_2:30 正确 |
| L3 | 加第 4 分支 `score>=95 → prefect` | ✅ 三分支路由全对（prefect 拼错但一致所以能跑） |
| L4 | 加 `max_count` 防死循环 | ✅ 两个测试都对 |
| L5 | 继承 MessagesState 加 msg_count | ✅ 消息累积=3，计数=3 |
| L6 | 改条件边"含『联网』强制联网" | ✅ Q1→generate，Q2→search_web→generate |

---

## 8. 今天踩的坑（都验证过）

1. **子目录文件 import 失败**：文件放 `LangGraph/` 下 `from services import ...` 报 `No module named 'services'`。**修法**：从项目根目录用 `python -m LangGraph.xxx` 运行（`-m` 把当前目录加进模块搜索路径）。
2. **print 验证不能省**：管道输出时 Python 会缓冲 print，看不到输出。**加 `-u`（无缓冲）** 或确认 flush。更重要的原则：**"能跑"≠"验证对了"**——要能看到走了哪条路才算验证。
3. **checkpointer 必须传 thread_id**：`compile(checkpointer=...)` 后 `invoke` 必须带 `config={"configurable":{"thread_id":...}}`。

---

## 9. 还没学的高级功能（按需再补）

| 功能 | 一句话 |
|------|--------|
| create_agent / ReAct | LangChain 封装好的 Agent 高层 API（项目 agent.py 已用） |
| ToolNode + tools_condition | 工具列表自动变节点、自动路由 |
| 流式输出 astream | 逐 token/逐事件流式返回（生产对接前端必用） |
| 持久化 checkpointer | InMemorySaver → Postgres/Redis（重启不丢记忆） |
| 长期记忆 Store | 跨 session 的语义记忆 |
| 子图 Subgraph | 一个图嵌进另一个图当节点 |
| 多 Agent 协作 | 主管-工人模式 |
| interrupt 人工介入 | 图暂停等人工确认 |
| 并行分支 / Send | 一个节点派发多个并行任务再汇合 |
| LangGraph Platform | 部署成独立 API 服务 |

**建议**：核心够用了，按需学。最值得先补的 2 个：流式输出 astream、create_agent/ReAct。

---

## 10. 明天预告：Agentic RAG

**一句话**：Agentic RAG 不是新的"表示"，而是**用 Agent 控制检索过程**——决定要不要检索、怎么改写查询、多轮检索、信息不够转联网、多源组合。

你已经用 `agent_flow.py` 摸到它的核心闭环了（检索→评估相关度→条件分支）。明天在此基础上系统学。

**另一个概念 Graph RAG**：换的是"知识表示"（知识图谱 + 社区摘要 + local/global 查询），构建成本高、基建重，**概念了解即可**，不是学习重点。

**两条轴的心智模型**：
- 表示层（轴1）：向量相似度 ↔ 知识图谱
- 控制层（轴2）：固定流程 ↔ Agent 决策
- Agentic 和 Graph 不冲突，可叠加。

---

## 一句话总结

> **LangGraph = 用"黑板(State) + 工位(Node) + 传送带(Edge)"把 Agent 流程画成可控制的图，支持分支和循环。** 核心 API 就 5 个（StateGraph / add_node / add_edge / add_conditional_edges / compile+invoke），配合 checkpointer 做记忆。你已能读懂并修改项目里的 agent_flow.py。
