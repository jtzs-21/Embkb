"""逐页识别扫描 PDF，复用客户端并限制图片峰值内存。"""

import base64
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pymupdf as fitz
import httpx
from openai import OpenAI

from embkb.config import settings
from embkb.core.paths import DATA_DIR
from embkb.core.index_state import atomic_json

_DESCRIPTION_PROMPT = (
    "这是文档的一页，可能是扫描件或原理图。"
    "请完整转录可读文字、标题、标签和元器件标注；"
    "若有图表或电路，描述结构、连接关系和关键元器件。"
    "保留原文参数、型号、单位，使用简体中文，不要猜测看不清的内容。"
    "先转录全部关键文字和参数，再简要说明结构；不要花篇幅描述装饰、颜色或外观。"
)


def _client() -> OpenAI:
    """创建具有明确超时和有限重试的多模态连接。"""
    return OpenAI(
        api_key=settings.mimo_api_key, base_url=settings.mimo_base_url,
        timeout=60, max_retries=2, http_client=httpx.Client(trust_env=False, timeout=60),
    )


def describe_image(
    image_bytes: bytes, mime_type: str = "image/png", prompt: str | None = None,
    *, client: OpenAI | None = None,
) -> str:
    """识别单页，外部传入的客户端由调用方管理。"""
    active = client or _client()
    try:
        data_url = f"data:{mime_type};base64," + base64.b64encode(image_bytes).decode("ascii")
        limit = settings.mimo_max_output_tokens
        for attempt in range(2):
            response = active.chat.completions.create(
                model=settings.mimo_model,
                messages=[{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": prompt or _DESCRIPTION_PROMPT},
                ]}],
                extra_body={"thinking":{"type":"disabled"}},
                max_tokens=limit,
            )
            if not response.choices:
                raise ValueError("图像识别没有返回结果")
            choice = response.choices[0]
            if choice.finish_reason == "length":
                if attempt==0 and limit<16384:
                    limit = min(limit*2,16384)
                    continue
                raise ValueError("图像识别输出被截断，未发布不完整结果")
            text = (choice.message.content or "").strip()
            if not text:
                raise ValueError("图像识别未返回有效正文")
            return text
    finally:
        if client is None:
            active.close()


def pdf_to_images(pdf_bytes: bytes, dpi: int = 150, *, pages: list[int] | None = None) -> Iterator[tuple[bytes, str]]:
    """逐页渲染图片，关闭迭代器时立即释放 PDF。"""
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        selected = list(range(1,len(document)+1)) if pages is None else sorted(set(pages))
        if any(isinstance(page,bool) or not isinstance(page,int) or page<1 or page>len(document) for page in selected):
            raise ValueError("PDF物理页码超出范围")
        if len(selected) > settings.mimo_max_pages:
            raise ValueError(f"多模态识别最多处理 {settings.mimo_max_pages} 页，请拆分文档")
        for number in selected:
            yield document[number-1].get_pixmap(dpi=dpi).tobytes("png"), "image/png"


def describe_pdf_pages(pdf_bytes: bytes, *, pages: list[int] | None = None) -> list[str]:
    """复用一个模型连接顺序识别页面，始终只保留当前页图片。"""
    with fitz.open(stream=pdf_bytes,filetype="pdf") as document:
        selected = list(range(1,len(document)+1)) if pages is None else sorted(set(pages))
        if any(isinstance(page,bool) or not isinstance(page,int) or page<1 or page>len(document) for page in selected):
            raise ValueError("PDF物理页码超出范围")
    if len(selected)>settings.mimo_max_pages: raise ValueError("多模态页数超过上限")
    cache = DATA_DIR / "multimodal_cache"
    cache.mkdir(parents=True,exist_ok=True)
    results,paths = {},{}
    for number in selected:
        path = cache / (page_cache_key(pdf_bytes,number)+".json")
        paths[number] = path
        if path.exists():
            body = json.loads(path.read_text(encoding="utf-8"))
            if body.get("text","").strip(): results[number] = body["text"]
    pending = [number for number in selected if number not in results]
    if pending:
        with _client() as client:
            for number,(image_bytes,mime) in zip(pending,pdf_to_images(pdf_bytes,pages=pending)):
                text = describe_image(image_bytes,mime,client=client)
                atomic_json(paths[number],{"page":number,"model":settings.mimo_model,"text":text})
                results[number] = text
    return [f"[第{number}页]\n{results[number]}" for number in selected]


def page_cache_key(pdf_bytes: bytes,number: int) -> str:
    identity = [hashlib.sha256(pdf_bytes).hexdigest(),number,settings.mimo_model,
                hashlib.sha256(settings.mimo_base_url.encode()).hexdigest(),_DESCRIPTION_PROMPT,
                settings.mimo_max_output_tokens,"thinking_disabled_v1",150]
    return hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()
