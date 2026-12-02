# 学习笔记：Agentic RAG（3 课实战）

> 日期：2026-08-09
> 定位：从零搭出一个完整的 Agentic RAG（查询路由 + 多轮检索循环 + 联网兜底）
> 前置：LangChain 基础 + LangGraph 六课（见《学习笔记_LangGraph_2026-08-08.md》）
> 产物：`LangGraph/agentic_rag.py`

---

## 目录

1. [概念：Agentic RAG 是什么](#1-概念agentic-rag-是什么)
2. [第 1 课：概念 + 你的家底](#2-第-1-课概念--你的家底)
3. [第 2 课：多轮检索循环（核心）](#3-第-2-课多轮检索循环核心)
4. [第 3 课：查询路由（要不要检索）](#4-第-3-课查询路由要不要检索)
5. [完整图 + 最终代码](#5-完整图--最终代码)
6. [今天踩的 4 个坑（都验证过）](#6-今天踩的-4-个坑都验证过)
7. [LangGraph 精讲补充](#7-langgraph-精讲补充)

---

## 1. 概念：Agentic RAG 是什么

> **Agentic RAG = 让 LLM 当"检索的决策者"**：自己决定要不要检索、怎么改查询、查一次够不够、不够怎么办。

```
传统 RAG：问题 → 查一次 → 拼prompt → 回答（一条直线，不回头）
Agentic RAG：问题 → 判断要不要查 → 查 → 评估够不够
            ├─ 够 → 回答
            └─ 不够 → 改写查询再查 ↺ → 够 → 回答
```

**核心区别就一条：有没有"评估 + 循环"这个闭环。**

### 两条轴的心智模型（重要）
- **轴1（表示层）**：知识怎么存？向量相似度 ↔ 知识图谱（Graph RAG）
- **轴2（控制层）**：检索过程谁控制？固定流程 ↔ Agent 决策（Agentic RAG）
- Agentic 和 Graph 不冲突，可叠加

---

## 2. 第 1 课：概念 + 你的家底

你已有的零件（全能用上）：
| 已有的 | 在 Agentic RAG 里的角色 |
|--------|------------------------|
| `vectorstore.search_hybrid` | 检索器 |
| `services.query_transform.transform_query` | 查询改写（可选） |
| `agent_flow.py` 相关度阈值 | 评估器 |
| LangGraph 循环 | 让"评估→重试"转起来 |

**你已经有了 80% 的零件，只缺"循环重试"那一环。** agent_flow.py 现在是"查一次不够就联网"，缺的是"不够先改写查询再查一次"。

### 改写查询的关键洞察
> 让**模型在循环节点里改写**，它能带着**上一轮检索结果**去生成新查询（有前因后果）；而现成的 `transform_query` 是孤立地改写问题，不知道上一轮查到了什么。

---

## 3. 第 2 课：多轮检索循环（核心）

### 设计图
```
START → retrieve_kb（查库，写 kb_results）
        │ 条件边 should_retry：
        ├─ 有结果 ──────────────► generate → END
        └─ 没结果：
            ├─ retries < MAX → rewrite_query（改写+计数+1）
            │                     └──► 回到 retrieve_kb ↺
            └─ retries >= MAX → search_web → generate → END
```

### 关键代码（agentic_rag.py 骨架）
```python
NO_RESULTS = "__NO_RESULTS__"
MAX_RETRIES = 2
RELEVANCE_THRESHOLD = 0.5

class AgenticState(TypedDict):
    question: str
    kb_results: str
    web_results: str
    retries: int
    answer: str

async def retrieve_kb(state) -> dict:
    hits = vectorstore.search_hybrid(state["question"], top_k=3)
    if not hits or hits[0]["rerank_score"] < RELEVANCE_THRESHOLD:
        return {"kb_results": NO_RESULTS}      # 没查到 → 标记
    text = "\n\n".join(f"[{i+1}] {h['text']}" for i, h in enumerate(hits))
    return {"kb_results": text}

def should_retry(state) -> str:
    if state["kb_results"] != NO_RESULTS:
        return "generate"
    if state["retries"] < MAX_RETRIES:
        return "rewrite"
    return "search_web"

async def rewrite_query(state) -> dict:
    # 让模型带上一轮结果改写查询，retries+1
    prompt = (
        "你是查询改写助手。上一轮用以下问题检索知识库，没有查到足够信息。\n"
        f"原问题：{state['question']}\n上一轮结果：{state['kb_results']}\n\n"
        "请把问题改写成更可能命中知识库的新查询。只输出新查询。"
    )
    resp = await chat_model.ainvoke([HumanMessage(content=prompt)])
    return {"question": resp.content.strip(), "retries": state["retries"] + 1}
```

### 循环形成的关键一行
```python
graph.add_edge("rewrite_query", "retrieve_kb")   # 改写完，回查库 → 成环
```

---

## 4. 第 3 课：查询路由（要不要检索）

### 动机
不是所有问题都要检索（寒暄"你好"去查库纯浪费）。Agent 应自己判断。

### 路由条件边（START 出发）
```python
def route_question(state) -> str:
    q = state["question"].strip()
    simple_keywords = ["你好", "谢谢", "你是谁", "再见", "在吗"]
    if any(k in q for k in simple_keywords):
        return "generate"      # 不检索，直接答
    return "retrieve"          # 走检索

graph.add_conditional_edges(
    START, route_question,
    {"generate": "generate", "retrieve": "retrieve_kb"},
)
# 注意：要删掉原来的 graph.add_edge(START, "retrieve_kb")，否则入口有两路
```

### 关键理解：图只执行"走过的路径"
寒暄"你好"路径：`START → route_question → generate → END`
- `route_question` ✅ 执行（路由判断）
- `generate` ✅ 执行（生成回答）
- `retrieve_kb` / `should_retry` / `rewrite_query` / `search_web` ❌ **全不执行**
- **边是连接不是函数**：`add_edge` 定义的连接只有图走到那条路才被使用；条件边的路由函数只有走到那条条件边才被调用

---

## 5. 完整图 + 最终代码

```
START → route_question
        ├─ 简单问题 → generate → END
        └─ 复杂问题 → retrieve_kb
            │ 条件边 should_retry：
            ├─ 有结果 → generate → END
            └─ 没结果：
                ├─ retries<MAX → rewrite_query → 回 retrieve_kb ↺
                └─ retries>=MAX → search_web → generate → END
```

generate 节点要点（源分离 + 安全读取）：
```python
async def generate(state) -> dict:
    context_parts = []
    kb = state.get("kb_results")          # .get() 安全读，可能不存在
    if kb and kb != NO_RESULTS:
        context_parts.append(f"【知识库资料】\n{kb}")
    if state.get("web_results"):
        context_parts.append(f"【联网搜索资料】\n{state['web_results']}")
    context = "\n\n".join(context_parts) or "（没有任何检索到资料）"
    resp = await chat_model.ainvoke([
        SystemMessage(content="你是知识库问答助手，根据资料回答问题，资料不足要说明。"),
        HumanMessage(content=f"资料：{context}\n问题：{state['question']}"),
    ])
    return {"answer": resp.content}
```

运行命令（从项目根目录）：
```
.venv\Scripts\python.exe -m LangGraph.agentic_rag
```

---

## 6. 今天踩的 4 个坑（都验证过）

1. **检索到了 ≠ 有答案**：`search_hybrid` 永远返回 top-k，哪怕都不相关。必须用 `hits[0]["rerank_score"] < RELEVANCE_THRESHOLD` 判断"真查到 vs 没查到"（光 `if not hits` 判断不对——恐龙问题也返回 3 条简历片段，rerank 0.39<0.5）。

2. **TypedDict 声明 ≠ 运行时有值**：字段声明了，但如果某条路径跳过了写它的节点，运行时就**没有这个键**。读可能不存在的字段要用 `.get()`。**且判断和取值都要用 `.get()`**——`if state.get("kb") != NO_RESULTS: ... state["kb"]` 会在 if 体里 KeyError（因为 None != NO_RESULTS 成立走进去，`state["kb"]` 又崩）。正确：先 `kb = state.get("kb_results")` 存变量，再 `if kb and kb != NO_RESULTS`。

3. **局部变量 vs state 字段**：自己拼的字符串用变量名（`{context}`），从黑板取的才用 `state[...]`。写 `state[context]` = 拿长字符串当 key 查黑板 → KeyError。

4. **图只执行走过的路径**：没走到分支上的节点/条件边函数不执行。寒暄路径不会碰 retrieve_kb/should_retry/rewrite_query/search_web。

---

## 7. LangGraph 精讲补充

| 概念 | 要点 |
|------|------|
| `.get()` vs `[]` | `state["k"]` 键不存在→KeyError；`state.get("k")`→None；`state.get("k", 默认)`→默认值 |
| 条件边三参数 | `add_conditional_edges(源节点, 路由函数, {key: 节点名})` |
| 循环 | 条件边映射表里 key 指向自己/上游节点 = 环 |
| checkpointer | 用了就必须在 invoke 传 `config={"configurable":{"thread_id":...}}` |
| 子目录运行 | 从项目根目录用 `python -m 包.模块`，否则找不到项目包 |

---

## 一句话总结

> **Agentic RAG = 传统 RAG + LangGraph 的"评估与循环"**：Agent 决定要不要检索（路由）、查一次不够就带结果改写查询再查（循环）、重试耗尽转联网兜底。核心就三个新东西：**相关度阈值评估、循环回查、查询路由**。
