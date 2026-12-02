"""FastAPI 应用组装：中间件、异常处理、路由挂载、前端静态文件；启动入口在仓库根的 main.py。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from embkb.config import settings
from embkb.core.exception_handlers import register_exception_handlers
from embkb.core.paths import FRONTEND_DIST
from embkb.llm.memory import memory_backend
from embkb.routers import agent, chat, experiments, impact, rag, tools
from embkb.workers.supervisor import ensure_index_worker, index_worker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """应用启动即拉起索引 worker，关闭时带着它一起走。

    上传接口只落盘建任务，真正解析/向量化靠 worker——以前它要另开一个终端，
    忘了开就一直「排队中」。现在跟服务同生共死，少一个必踩的坑。
    """
    ensure_index_worker()
    try:
        yield
    finally:
        index_worker.stop()


app = FastAPI(title="私有知识库智能问答系统", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_headers=["*"],
    allow_methods=["*"],
)

register_exception_handlers(app)

app.include_router(chat.router)
app.include_router(rag.router)
app.include_router(impact.router)
app.include_router(experiments.router)
app.include_router(agent.router)
app.include_router(tools.router)

if FRONTEND_DIST.is_dir():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIST), name="static")

_INDEX = FRONTEND_DIST / "index.html"

_NOT_BUILT = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>前端尚未构建</title></head>
<body style="font-family:system-ui;max-width:44em;margin:12vh auto;padding:0 1.5em;line-height:1.7">
<h1 style="font-size:1.25rem">前端还没构建</h1>
<p>后端 API 已经跑起来了，但 <code>web/dist</code> 不存在，所以没有页面可以给你。</p>
<p>在仓库根目录执行：</p>
<pre style="background:#f4f4f4;padding:.75em 1em;border-radius:4px">cd web
npm install
npm run build</pre>
<p>然后刷新本页。改前端时另开一个终端跑 <code>npm run dev</code>，
用 <code>http://127.0.0.1:5173/</code>（它会自动把 /api 代理到 8000）。</p>
<p>只想调 API 的话：<a href="/docs">/docs</a></p>
</body></html>"""


@app.get("/")
async def root():
    """首页：返回前端构建产物。未构建时给一句能照做的指引，而不是 500。"""
    if not _INDEX.is_file():
        return HTMLResponse(_NOT_BUILT, status_code=503)
    return FileResponse(_INDEX)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "memory_backend": memory_backend,
        "index_generation": settings.index_generation,
        "index_collection": settings.milvus_collection,
        "index_worker": index_worker.status(),
    }
