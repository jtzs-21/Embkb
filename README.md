# Embkb · 嵌入式工程知识助手

Embkb 是一个面向嵌入式开发者的私有知识库与调试工作台，用来查芯片手册、核对外设配置，并根据实际读数排查问题。你可以上传 PDF 手册、Word 文档或 Markdown 笔记。提问后，系统用关键词与向量混合检索定位证据，在回答里标出引用片段、原文小节或 PDF 页码，方便回到资料核对。问题缺少芯片型号、时钟频率等关键条件时，系统可以先追问。历史会话可以回看当时使用的证据。

以 STM32F103C8T6 上的 CAN 收帧异常为例，你可以先用实际 PCLK1 和目标波特率计算位时序，再解码 `CAN_BTR` 或接收 FIFO 寄存器，把 HAL 初始化参数、日志和寄存器读数带入收帧诊断，查看下一步该测什么。专题里的引用可定位到 RM0008 对应章节和页码。

仓库附带 [嵌入式语料](data/embedded_kb)，共 24 篇主题长文，覆盖 MCU、RTOS、通信总线、嵌入式 Linux 等 18 个方向。更新手册时，可以比较版本之间的章节或页面，查看哪些历史引用和评测题受到影响。检索调试页支持用同一道题比较不同策略的召回片段、实际送给模型的证据和回答覆盖情况。

## 功能

- **知识库问答**。Milvus 原生 BM25 与向量双路召回，经 RRF 融合、父块合并和模型重排后生成带引用的回答。LangGraph 负责复杂问题的补充检索，可根据缺失条件追问或在证据不足时拒答。前端通过 SSE 展示检索和生成进度。
- **资料入库与索引管理**。异步处理 PDF、Office、Markdown、HTML、CSV 和文本。扫描件与图纸可由小米 MiMo 补充识别。入库支持敏感信息脱敏、去重、质量检查和标题路径切分。候选索引独立构建和校验，支持版本切换与回滚。
- **STM32F103C8T6 CAN 专题**。在「知识库问答」的输入区选择专题，可查看 RM0008 Rev 9 的章节与物理页，查询 12 个 bxCAN 寄存器的地址、位域及读数解码。位时序工具按 PCLK1、目标波特率、采样点和容差给出候选配置与 `CAN_BTR` 编码。收帧诊断结合 HAL 配置、日志和寄存器读数更新排查建议。专题资料独立于 Milvus 索引。
- **会话与证据回放**。历史页支持恢复会话。新知识库问答可保存检索步骤、引用片段和索引或资料包版本。配置 Redis 后，会话默认保留 7 天。Redis 不可用时使用进程内记忆。
- **文档变更影响**。在「文档库 → 变更影响」比较 PDF、Markdown 或 UTF-8 文本版本，查看受影响的历史引用和评测题。可根据候选文件的 SHA-256 锁定重跑输入。无文本的 PDF 页按缩略图对比。
- **RAG A/B 实验**。在「检索调试 → A/B 实验」固定题目、索引和生成模板，对照两种检索策略的召回、入模证据、关键事实覆盖与首字延迟，结果可导出为 JSON。
- **Agent 与 Dify**。本地 ReAct Agent 可调用知识库和联网搜索。Dify 可通过单独的 Service API 接入工作台，也可使用带 API Key 鉴权的 [知识检索工具](dify/openapi_kb_search.yaml)。

## 快速开始

准备 Python 3.14、[uv](https://docs.astral.sh/uv/)、Node.js 22 和支持原生 BM25 的 [Milvus 2.6](https://milvus.io/docs/install_standalone-docker-compose.md)。启动 Milvus 后，确认应用能连接到默认端口 `19530`。Redis 用于持久化会话，可按需启动。

```bash
git clone https://github.com/jtzs-21/Embkb.git
cd Embkb
uv sync --locked
npm --prefix web ci
npm --prefix web run build
```

在仓库根目录创建 `.env`，填入服务凭据。百炼接入地址应与账号所在地域一致，下面以中国内地为例。

```dotenv
DEEPSEEK_API_KEY=your-deepseek-key
EMBEDDING_API_KEY=your-dashscope-key
EMBEDDING_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
TAVILY_API_KEY=your-tavily-key
MILVUS_URL=http://127.0.0.1:19530
MILVUS_DATABASE=Embkb
```

| 可选配置 | 用途 |
| --- | --- |
| `EMBEDDING_MODEL`、`EMBEDDING_DIMENSION`、`RERANK_MODEL` | 覆盖 [配置默认值](src/embkb/config.py)。嵌入模型及维度需与索引一致 |
| `REDIS_URL` | 会话持久化地址，默认 `redis://localhost:6379/3` |
| `SESSION_MEMORY_BACKEND=memory` | 本地开发时使用进程内会话 |
| `MIMO_API_KEY` | 启用扫描件与图纸的多模态识别 |
| `DIFY_BASE_URL`、`DIFY_API_KEY` | 启用工作台的 Dify 问答 |
| `TOOL_API_KEY` | 为知识检索工具配置请求头 `X-API-Key` |

首次使用时导入内置语料，再启动工作台。服务会自动启动和停止索引 worker，上传任务进度可在文档库或 API 中查看。

```bash
uv run --locked python -m embkb.cli.ingest_kb
uv run --locked python main.py
```

打开 `http://127.0.0.1:8000`。交互式 API 文档位于 `/docs`，`GET /health` 提供会话和索引 worker 状态。前端开发时保持后端运行，在另一个终端执行 `npm --prefix web run dev`，访问 `http://127.0.0.1:5173`。

### 重建索引

重建已有索引时，先计划候选版本。随后通过清单构建、验证并激活。下面的 `--reparse-all` 会重新解析全部语料，`--keep-extra` 会保留已有的用户上传文档。

```bash
uv run --locked python -m embkb.cli.index_versions plan --name rebuild_v2
uv run --locked python -m embkb.cli.index_versions build --manifest data/index_versions/rebuild_v2/manifest.json --reparse-all --keep-extra
uv run --locked python -m embkb.cli.index_versions verify --manifest data/index_versions/rebuild_v2/manifest.json
uv run --locked python -m embkb.cli.index_versions activate --manifest data/index_versions/rebuild_v2/manifest.json
```

重启 API 和 worker 后会加载新的 Milvus 集合与 SQLite 父块库。上一版仍可用时，可用 `rollback --manifest data/index_versions/rebuild_v2/manifest.json` 回滚，再重启服务。

## 主要 API

| 场景 | 方法与路径 |
| --- | --- |
| 知识库问答 | `POST /api/rag/ask`、`POST /api/rag/ask_smart`、`POST /api/rag/ask/stream` |
| 检索调试 | `GET /api/rag/debug` |
| STM32 CAN | `GET /api/rag/can/chip`、`GET /api/rag/can/register`、`POST /api/rag/can/timing`、`POST /api/rag/can/diagnose` |
| 上传与任务 | `POST /api/rag/upload`、`GET /api/rag/upload/jobs`、`GET /api/rag/upload/jobs/{job_id}` |
| 文档列表与删除 | `GET /api/rag/documents`、`DELETE /api/rag/documents/{doc_id}` |
| 文档变更影响 | `GET /api/rag/impact/indexes`、`POST /api/rag/impact/compare`、`POST /api/rag/impact/rerun` |
| RAG A/B 实验 | `GET /api/rag/experiments/cases`、`POST /api/rag/experiments/compare` |
| 对话与历史 | `POST /api/chat/stream`、`GET /api/chat/sessions`、`GET /api/chat/sessions/{session_id}` |
| Agent 与 Dify | `POST /api/agent/chat`、`POST /api/chat/dify`、`POST /api/tools/kb_search` |

三个知识库问答接口都接受 `"scope": "stm32f103c8t6-can"`。流式知识库问答可传入 `session_id` 保存本轮证据，并在追问时使用会话上下文。

## 评测

[题集 v6.0.0](evaluation/dataset.json) 共 50 题，其中 42 题有必需来源标注，可计入检索指标。文档命中按来源计分，章节命中要求命中标注章节，字面证据命中要求片段包含 [标注引文](evaluation/evidence.json)。题目标注经过模型辅助复核。

**检索基线**采用 `reparse_20261030` 索引，在 2026-10-30 运行，以下为 Top-5 结果。

| 方法 | 文档命中 | 章节命中 | 字面证据命中 | 文档 MRR | 文档 nDCG |
| --- | ---: | ---: | ---: | ---: | ---: |
| 纯向量 | 97.6% | 83.3% | 83.3% | 0.884 | 0.907 |
| BM25 | 95.2% | 81.0% | 78.6% | 0.821 | 0.855 |
| 混合检索 | 100% | 95.2% | 95.2% | 0.960 | 0.971 |
| 混合检索，关闭父块合并 | 100% | 95.2% | 95.2% | 0.948 | 0.962 |

**端到端基线**于 2026-11-24 在同一索引上运行，仅查本地知识库，模型辅助判定 **44/50 通过**，执行错误 0。六道未通过题都进入了检索前的澄清分支。两项基线使用 `qwen3.7-text-embedding-flash`、`qwen3.7-text-rerank` 和 `deepseek-flash`，属于对应索引与配置的历史实测。

```bash
uv run --locked python -m embkb.eval.showcase --methods vector bm25 hybrid hybrid_no_merge
uv run --locked python -m embkb.eval.rag_regression --judge --local-only
```

逐题结果由脚本写入本地 `evaluation/results/`。自动化回归可单独运行。

```bash
uv run --locked python -m pytest -q
npm --prefix web test
npm --prefix web run typecheck
```

## 项目结构

| 路径 | 内容 |
| --- | --- |
| [`src/embkb`](src/embkb) | FastAPI、LangChain、LangGraph。包含文档入库、检索问答、会话和评测实现 |
| [`web`](web) | Vue 3、TypeScript、Vite 工作台 |
| [`data/embedded_kb`](data/embedded_kb) | 内置嵌入式语料源文件 |
| [`evaluation`](evaluation) | 题集、引文和语料清单 |
| [`tests`](tests) | 后端自动化测试 |
| [`docs`](docs) | 学习笔记、练习和技术记录 |

前端工作台的部分组件结构与样式参考了 [SuperMew](https://github.com/icey1287/SuperMew)，见 [MIT 许可声明](web/LICENSE-SuperMew.txt)。
