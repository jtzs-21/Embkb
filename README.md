# Embkb · 嵌入式工程知识助手

Embkb 是一个面向嵌入式开发者的私有知识库与调试工作台。把芯片手册、调试记录和设计文档导入后，可以直接问「这项配置在哪一节」「两个版本改了什么」或「现在应该量哪一路信号」。回答带有它所使用的引用片段，含页码的 PDF 可按对应物理页核对。资料或问题缺少关键条件时，问答会视情况追问、补检索或提示证据不足。

仓库附带 [18 个方向的 24 篇嵌入式原文](data/README.md#语料目录与原文)，覆盖 MCU、RTOS、通信总线、驱动与嵌入式 Linux 等主题。STM32F103C8T6 CAN 专题自带版本化手册资料、寄存器数据和计算工具，可以独立于 Milvus 使用。

[上手流程](#上手流程) · [安装运行](#安装运行) · [工作原理](#工作原理) · [API 示例](#api-示例) · [评测与验证](#评测与验证) · [代码与目录导航](#代码与目录导航)

## 上手流程

### 查手册与回看证据

1. 在「文档库」上传手册或笔记。上传任务进入后台队列，界面会显示排队、处理、完成或失败。
2. 回到「知识库问答」输入具体问题，例如「STM32F103 的 APB1 时钟和 CAN 位时序有什么关系」。也可以把芯片型号、外设和当前时钟配置一同写入问题。
3. 展开回答的引用，查看文档名、命中的片段、原文小节和可用的 PDF 页码。展开检索详情可查看召回、合并、重排和证据预算。
4. 沿原会话追问时，系统可以补全「这款芯片」「这个寄存器」等指代。在历史页可以回看当轮回答、引用以及索引或资料包版本。

### 排查 STM32F103C8T6 CAN 收帧异常

在输入区切换到 STM32F103C8T6 CAN 专题。先到「位时序」输入实际 PCLK1、目标波特率与采样点，核对候选的 `CAN_BTR`。在「芯片资料」查询 12 个已收录 bxCAN 寄存器的地址、位域、复位值并解码实测值。然后在「收帧诊断」贴入 HAL 初始化参数、日志和寄存器读数，查看当前观测支持哪些排查步骤。专题引用含 RM0008 Rev 9 对应章节和页码，可结合数据手册与勘误交叉核对。

### 检查新版资料是否影响原有答案

在「文档库 → 变更影响」上传同一资料的新旧两个版本。系统按可提取的正文、章节或 PDF 物理页找出变化，定位与之相关的历史引用和评测题。扫描页可以按缩略图对比。对受影响的题进行重测时，接口用 SHA-256 核对候选文件，避免重测错版本。

想看差异来自召回还是回答时，可以打开「检索调试 → A/B 实验」。选择一道标注题和对照策略，比较召回片段、实际入模证据、回答对关键事实的覆盖和首字延迟。两组共用题目、索引和生成模板，结果可导出 JSON。

## 安装运行

### 1. 准备依赖

| 依赖 | 用途 |
| --- | --- |
| Python 3.14 和 [uv](https://docs.astral.sh/uv/) | 安装锁定依赖并启动 FastAPI |
| Node.js 22 | 安装依赖并构建 Vue 工作台 |
| 支持原生 BM25 的 [Milvus 2.6](https://milvus.io/docs/install_standalone-docker-compose.md) | 同时存储向量和供关键词检索的字段，默认端口为 `19530` |
| Redis（可选） | 持久化会话。不可用时使用进程内会话 |

```bash
git clone https://github.com/jtzs-21/Embkb.git
cd Embkb
uv sync --locked
npm --prefix web ci
npm --prefix web run build
```

### 2. 填写服务配置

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
| `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` | 切换对话模型和接入地址 |
| `EMBEDDING_MODEL`、`EMBEDDING_DIMENSION`、`RERANK_MODEL` | 覆盖[默认配置](src/embkb/config.py)。嵌入模型和维度须与活动索引一致 |
| `REDIS_URL`、`REDIS_SESSION_TTL_DAYS` | 会话存储地址与闲置过期天数，默认使用 `redis://localhost:6379/3` 和 7 天 |
| `SESSION_MEMORY_BACKEND=memory` | 明确使用进程内会话，适合本地开发 |
| `MIMO_API_KEY` | 启用扫描件或图纸的多模态识别 |
| `DIFY_BASE_URL`、`DIFY_API_KEY` | 启用工作台的 Dify 问答 |
| `TOOL_API_KEY` | 保护对外检索工具的 `X-API-Key` 请求头 |

### 3. 导入并启动

启动 Milvus。首次使用通用知识库时，先导入内置语料，再启动工作台。

```bash
uv run --locked python -m embkb.cli.ingest_kb
uv run --locked python main.py
```

- 工作台打开 `http://127.0.0.1:8000`。`/docs` 提供交互式 API 文档，适合直接试发下面的示例。
- `GET /health` 返回当前索引代、集合、会话后端和 worker 状态。上传长期停在等待时，可先检查 `index_worker`。
- 开发前端时保持后端运行，另开终端执行 `npm --prefix web run dev`，通过 `http://127.0.0.1:5173` 访问，Vite 会代理 API 请求。

## 工作原理

```mermaid
flowchart LR
    UI["Vue 工作台"] --> API["FastAPI 路由"]
    API -->|"上传文件"| JOB["SQLite 索引任务"]
    JOB --> WORKER["后台 worker"]
    WORKER --> PARSE["解析、清洗、切块"]
    PARSE --> STORE["Milvus 叶块与 SQLite 父块"]
    API -->|"知识库问答"| RAG["追问改写与路由"]
    RAG -->|"一般问题与复杂检索"| SEARCH["混合召回、父块合并与重排"]
    STORE --> SEARCH
    RAG -->|"STM32 CAN 专题"| PACK["芯片资料与确定性工具"]
    SEARCH --> MODEL["证据评定、补检索与回答"]
    PACK --> MODEL
    MODEL --> HISTORY["会话与证据回放"]
    MODEL -->|"SSE 步骤、正文与引用"| UI
```

- **资料入库。** HTTP 上传先暂存文件并创建任务。worker 认领任务，按格式提取文本，执行敏感信息脱敏、去重、标题路径切分和质量检查。配置 MiMo 后，扫描 PDF、图纸等可逐页补识别。支持 PDF、常见 Office 格式、Markdown、HTML、CSV 和纯文本。
- **混合检索。** Milvus 用 BM25 找型号、寄存器名等关键词，同时用向量匹配自然语言。RRF 融合两路排名，父块合并补全上下文，再由重排模型估计相关性。入模前按字符预算选择证据，引用记录实际采用的片段。
- **问答编排。** 一般问题走直接检索。复杂问题用 LangGraph 根据证据质量决定要不要改写、补检索或联网。请求设置 `allow_web: false` 时只使用本地知识库。前端可选择问题改写、HyDE 或 Step-back 检索模式。
- **存储与索引。** Milvus 管理叶块向量和 BM25 字段。SQLite 管理父块、文档元数据与上传任务。Redis 或进程内存保存会话。活动索引绑定对应的 Milvus 集合、SQLite 文件和嵌入模型指纹。

### 重建已有索引

候选索引单独构建。下面会重新解析语料并保留语料目录之外的已有上传文档。

```bash
uv run --locked python -m embkb.cli.index_versions plan --name rebuild_v2
uv run --locked python -m embkb.cli.index_versions build --manifest data/index_versions/rebuild_v2/manifest.json --reparse-all --keep-extra
uv run --locked python -m embkb.cli.index_versions verify --manifest data/index_versions/rebuild_v2/manifest.json
uv run --locked python -m embkb.cli.index_versions activate --manifest data/index_versions/rebuild_v2/manifest.json
```

激活通过后重启 API 和 worker，使它们读取新的版本绑定。上一版仍存在且能安全恢复时，可以用同一清单执行 `rollback` 并重启服务。索引与语料原文的位置见[数据目录导览](data/README.md)。

## API 示例

### 流式知识库问答

在 `/docs` 中打开 `POST /api/rag/ask/stream`，发送下面的 JSON。用同一个 `session_id` 提问可续接上下文。成功流包含步骤、正文增量和 `result`，后者包含 `answer`、`citations`、`trace` 与 `verdict`。

```json
{
  "question": "STM32 的 APB1 时钟对 CAN 位时序有什么影响？",
  "top_k": 5,
  "allow_web": false,
  "session_id": "kb-demo-01"
}
```

三个问答接口都接受 `"scope": "stm32f103c8t6-can"`。加上该字段会使用对应专题资料。通用知识库问答会从当前活动索引检索。

### bxCAN 位时序

向 `POST /api/rag/can/timing` 发送以下参数。在 36 MHz、500 kbps、87.5% 采样点和零误差容限下，首个候选的预分频为 9，BS1 为 6 个时间量子，BS2 为 1 个时间量子，`CAN_BTR` 编码为 `0x00050008`。响应也会附手册引用。

```json
{
  "pclk1_hz": 36000000,
  "bitrate_hz": 500000,
  "sample_point_pct": 87.5,
  "sjw": 1,
  "max_bitrate_error_ppm": 0
}
```

### 接口索引

| 场景 | 方法与路径 |
| --- | --- |
| 问答 | `POST /api/rag/ask`、`POST /api/rag/ask_smart`、`POST /api/rag/ask/stream` |
| 检索调试 | `GET /api/rag/debug` |
| STM32 CAN | `GET /api/rag/can/chip`、`GET /api/rag/can/register`、`POST /api/rag/can/timing`、`POST /api/rag/can/diagnose` |
| 上传与任务 | `POST /api/rag/upload`、`GET /api/rag/upload/jobs`、`GET /api/rag/upload/jobs/{job_id}` |
| 文档列表与删除 | `GET /api/rag/documents`、`DELETE /api/rag/documents/{doc_id}` |
| 文档变更影响 | `GET /api/rag/impact/indexes`、`POST /api/rag/impact/compare`、`POST /api/rag/impact/rerun` |
| RAG A/B 实验 | `GET /api/rag/experiments/cases`、`POST /api/rag/experiments/compare` |
| 对话与历史 | `POST /api/chat/stream`、`GET /api/chat/sessions`、`GET /api/chat/sessions/{session_id}` |
| 本地 Agent 与 Dify | `POST /api/agent/chat`、`POST /api/chat/dify`、`POST /api/tools/kb_search` |

Dify 可用 Service API 接入工作台，也可以导入 [OpenAPI 工具定义](dify/openapi_kb_search.yaml)并通过 `X-API-Key` 调用 Embkb 知识检索。

## 评测与验证

[题集 v6.0.0](evaluation/dataset.json) 有 50 道题，其中 42 道有必需来源标注，可计入检索指标。文档命中按来源计分，章节命中要求片段落在标注章节，字面证据命中要求片段包含[标注引文](evaluation/evidence.json)。题目标注经过模型辅助复核。

**检索基线**在 2026-10-30 使用 `reparse_20261030` 索引，以下是当时的 Top-5 结果。

| 方法 | 文档命中 | 章节命中 | 字面证据命中 | 文档 MRR | 文档 nDCG |
| --- | ---: | ---: | ---: | ---: | ---: |
| 纯向量 | 97.6% | 83.3% | 83.3% | 0.884 | 0.907 |
| BM25 | 95.2% | 81.0% | 78.6% | 0.821 | 0.855 |
| 混合检索 | 100% | 95.2% | 95.2% | 0.960 | 0.971 |
| 混合检索，关闭父块合并 | 100% | 95.2% | 95.2% | 0.948 | 0.962 |

**端到端基线**在 2026-11-24 使用同一索引与仅本地知识库模式。模型评审检查预期行为、回答正确性、证据忠实度和引用支撑，**44/50 通过**，执行错误 0。六道未通过题进入了检索前的澄清分支。两项历史基线使用 `qwen3.7-text-embedding-flash`、`qwen3.7-text-rerank` 与 `deepseek-flash`。复跑时记录使用的索引和模型配置，逐题结果写入本地 `evaluation/results/`。

```bash
uv run --locked python -m embkb.eval.showcase --methods vector bm25 hybrid hybrid_no_merge
uv run --locked python -m embkb.eval.rag_regression --judge --local-only
```

后端回归、前端协议测试与构建可单独运行。

```bash
uv run --locked python -m pytest -q
npm --prefix web test
npm --prefix web run typecheck
npm --prefix web run build
```

## 代码与目录导航

每个导览列出其子目录、文件用途及可点击的源码。沿目录继续进入即可找到具体文件。

| 目录 | 内容 |
| --- | --- |
| [`src/`](src/README.md) | Python 包布局与后端入口 |
| [`src/embkb/`](src/embkb/README.md) | 路由、请求模型、知识库问答、检索、后台索引、模型接入、CAN 与评测实现 |
| [`web/`](web/README.md) | Vue 工作台、构建配置、静态图标和浏览器检查 |
| [`data/`](data/README.md) | 18 个主题目录与 24 篇语料逐项说明，以及运行时数据的位置 |
| [`evaluation/`](evaluation/README.md) | 题集、证据表和语料清单 |
| [`scripts/`](scripts/README.md) | 语料检查、编辑及旧题集维护脚本 |
| [`test_files/`](test_files/README.md) | 上传样例、手册页和扫描图纸回归输入 |
| [`tests/`](tests/README.md) | 每个后端回归测试文件负责的行为 |
| [`docs/`](docs/README.md) | 技术笔记、源码规范、改动记录与练习 |
| [`dify/`](dify/README.md) | Dify 自定义检索工具的接口定义 |

| 根目录文件 | 用途 |
| --- | --- |
| [`README.md`](README.md) | 项目入口，包含使用流程、运行配置、评测和源码地图 |
| [`main.py`](main.py) | 通过 Uvicorn 启动开发服务 |
| [`pyproject.toml`](pyproject.toml) | 声明 Python 依赖、构建配置和 pytest 测试目录 |
| [`uv.lock`](uv.lock) | 锁定 Python 依赖版本 |
| [`.python-version`](.python-version) | 指定 uv 使用的 Python 版本 |
| [`.gitignore`](.gitignore) | 忽略密钥、日志、本地索引和依赖等生成数据 |
| [`PRODUCT.md`](PRODUCT.md) | 记录产品定位、交互设计决策和展示数据口径 |
| [`eval_set_standard.json`](eval_set_standard.json) | 由评测母集派生的紧凑题集，便于直接查看 |

前端的部分组件结构、样式及少量实现参考了 [SuperMew](https://github.com/icey1287/SuperMew)，见 [MIT 许可声明](web/LICENSE-SuperMew.txt)。
