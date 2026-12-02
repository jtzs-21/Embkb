"""FastAPI 全局异常处理器（可复用、无项目依赖），统一错误响应格式。"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)
from embkb.core.concurrency import QueueBusyError
from openai import RateLimitError, PermissionDeniedError, APIStatusError
from embkb.core.index_state import StaleIndexError


def register_exception_handlers(app: FastAPI) -> None:
    """给 app 注册全局异常处理器，统一错误响应格式。"""

    @app.exception_handler(QueueBusyError)
    async def busy_handler(request: Request,exc: QueueBusyError):
        return JSONResponse(status_code=429,content={"success":False,"code":429,"message":str(exc),"detail":None})

    @app.exception_handler(RateLimitError)
    async def upstream_limit_handler(request: Request,exc: RateLimitError):
        return JSONResponse(status_code=503,content={"success":False,"code":503,"message":"模型服务暂时限流，请稍后重试。","detail":None})

    @app.exception_handler(PermissionDeniedError)
    async def upstream_permission_handler(request: Request,exc: PermissionDeniedError):
        return JSONResponse(status_code=503,content={"success":False,"code":503,"message":"模型服务当前不可用，请检查服务配置。","detail":None})

    @app.exception_handler(StaleIndexError)
    async def stale_index_handler(request: Request,exc: StaleIndexError):
        return JSONResponse(status_code=409,content={"success":False,"code":409,"message":str(exc),"detail":None})

    @app.exception_handler(APIStatusError)
    async def upstream_status_handler(request: Request,exc: APIStatusError):
        return JSONResponse(status_code=503,content={"success":False,"code":503,"message":"模型服务当前不可用，请稍后再试。","detail":None})

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        """处理 HTTP 异常（HTTPException、404、422 等），返回统一格式。"""
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "code": exc.status_code,
                "message": str(exc.detail),
                "detail": None,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        """处理请求体校验失败（422），把字段错误展开成可读信息。"""
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "code": 422,
                "message": "请求参数校验失败",
                "detail": exc.errors(),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        """兜底：所有未捕获的异常。绝不把原始错误细节泄露给前端。"""
        logger.exception("未处理的异常: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "code": 500,
                "message": "服务器内部错误",
                "detail": None,
            },
        )
