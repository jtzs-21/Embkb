"""混合检索：Milvus 原生 BM25 + 稠密向量，RRF 融合 + 父块合并（auto-merging）+ 重排。"""

import re
import asyncio
import logging
import threading
import math
from collections.abc import Callable

from pymilvus import (
    AnnSearchRequest,
    DataType,
    Function,
    FunctionType,
    MilvusClient,
    RRFRanker,
)

from embkb.documents import document_store
from embkb.documents.document import Chunk
from embkb.retrieval.embedding import embedding_model
from embkb.retrieval.reranker import rerank
from embkb.config import settings

# 检索阶段进度回调 on_stage(阶段名, 读数)：管线走到那站时当场调用（trace 是返回后的一次性快照）；默认 None，不传的调用方行为不变。
OnStage = Callable[[str, dict], None]

MILVUS_URL = settings.milvus_url
DB_NAME = settings.milvus_database
COLLECTION_NAME = settings.milvus_collection
DIMENSION = settings.embedding_dimension

# VARCHAR 上限取宽：按实际内容存储不占空间，声明窄了超长块会直接报错。
TEXT_MAX_LEN = 65535
SOURCE_MAX_LEN = 1024
ID_MAX_LEN = 512

# RRF 的 k：标准经验值 60，压低名次靠后者的贡献
RRF_K = 60

MAX_PER_SOURCE = 2

# 同一父块下命中 ≥2 个叶块才合并回父块：只命中 1 个时父块不多给上下文，白放大文本量。
MERGE_MIN_HITS = 2

# 重排载荷限条数/字数：父块大、候选多时全塞会白花调用费还可能超时；超出上限的候选不送重排但保留在结果里。
RERANK_CANDIDATE_LIMIT = 30
RERANK_DOC_CHAR_LIMIT = 4000
RERANK_TOTAL_CHAR_LIMIT = 60000

_OUTPUT_FIELDS = ["id", "text", "source", "chunk_id", "parent_id"]
if settings.milvus_page_metadata:
    _OUTPUT_FIELDS += ["page_start","page_end"]

_DENSE_PARAMS = {"metric_type": "COSINE", "params": {"ef": 64}}

# 稀疏检索参数；刻意不加 drop_ratio_search——剪最弱查询词会掉命中率（查询词本就少，剪掉的常是关键专有名词）。
_SPARSE_PARAMS = {"metric_type": "BM25"}

_client: MilvusClient | None = None
_ready_client = None
_client_lock = threading.RLock()
logger = logging.getLogger(__name__)


def get_client() -> MilvusClient:
    """线程安全地初始化客户端和集合，热路径复用已准备的连接。"""
    global _client, _ready_client
    with _client_lock:
        if _client is None:
            client = MilvusClient(MILVUS_URL, timeout=20)
            if DB_NAME not in client.list_databases():
                client.create_database(db_name=DB_NAME)
            client.use_database(db_name=DB_NAME)
            _client = client
        if _ready_client is not _client:
            if not _client.has_collection(collection_name=COLLECTION_NAME):
                if settings.index_generation != "legacy" or document_store.list_documents():
                    raise RuntimeError("活动向量索引不存在，拒绝创建空集合覆盖既有文档目录")
                _create_collection(_client)
            _ready_client = _client
        return _client


def _create_collection(client: MilvusClient) -> None:
    """建集合：显式声明字段 + BM25 Function + 两路索引（BM25 Function 要求字段显式声明，不能用 create_collection 快速接口）。"""
    # enable_dynamic_field=True：未声明字段也能塞，加字段时不必重建向量库（声明字段仍是首选）。
    schema = MilvusClient.create_schema(auto_id=True, enable_dynamic_field=True)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field("vector", DataType.FLOAT_VECTOR, dim=DIMENSION)
    schema.add_field(
        "text",
        DataType.VARCHAR,
        max_length=TEXT_MAX_LEN,
        enable_analyzer=True,
        analyzer_params={"type": "chinese"},
    )
    # 稀疏向量：不在写入时提供，由下面的 BM25 Function 从 text 自动算出来
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("source", DataType.VARCHAR, max_length=SOURCE_MAX_LEN)
    schema.add_field("chunk_id", DataType.VARCHAR, max_length=ID_MAX_LEN)
    # parent_id：上一级 id，合并靠它分组；合并后改写为「父块的父块」，第二跳（L2→L1）能接着往上走
    schema.add_field("parent_id", DataType.VARCHAR, max_length=ID_MAX_LEN)
    schema.add_field("page_start",DataType.INT64,default_value=0)
    schema.add_field("page_end",DataType.INT64,default_value=0)

    schema.add_function(
        Function(
            name="bm25",
            function_type=FunctionType.BM25,
            input_field_names=["text"],
            output_field_names=["sparse"],
        )
    )

    index_params = client.prepare_index_params()
    index_params.add_index(
        field_name="vector",
        index_type="HNSW",
        metric_type="COSINE",
        params={"M": 16, "efConstruction": 256},
    )
    # 稀疏倒排索引；drop_ratio_build=0.2 丢最弱 20% 词项，索引更小、对召回影响很小
    index_params.add_index(
        field_name="sparse",
        index_type="SPARSE_INVERTED_INDEX",
        metric_type="BM25",
        params={"drop_ratio_build": 0.2},
    )
    client.create_collection(
        collection_name=COLLECTION_NAME,
        schema=schema,
        index_params=index_params,
    )


def insert_chunks(chunks: list[Chunk], source: str, *, content_hash: str | None = None, vectors: list[list[float]] | None = None) -> int:
    """先完成向量化，再幂等写入向量和 SQLite；发布失败补偿本次来源。"""
    leaves = [c for c in chunks if c.level == 3]
    if not leaves:
        return 0
    if vectors is None:
        vectors = embedding_model.embed_documents([c.text for c in leaves])
    if len(vectors) != len(leaves):
        raise ValueError("向量返回条数与叶块数不符")
    if any(len(vector)!=DIMENSION or any(not math.isfinite(value) for value in vector) for vector in vectors):
        raise ValueError("向量维度或数值无效，未替换任何既有数据")
    parents = [
        {"chunk_id": c.chunk_id, "parent_id": c.parent_id, "root_id": c.root_id,
         "source": source, "level": c.level, "text": c.text,"page_start":c.page_start,"page_end":c.page_end}
        for c in chunks if c.level < 3
    ]
    data = [
        {"vector": vector, "text": leaf.text, "source": source,
         "chunk_id": leaf.chunk_id, "parent_id": leaf.parent_id,"page_start":leaf.page_start,"page_end":leaf.page_end}
        for leaf, vector in zip(leaves, vectors)
    ]
    client = get_client()
    try:
        delete_by_source(source)
        for offset in range(0, len(data), 128):
            client.insert(collection_name=COLLECTION_NAME, data=data[offset:offset + 128], timeout=30)
        document_store.publish_index(source, parents, len(leaves), content_hash)
    except Exception:
        try:
            delete_by_source(source)
            document_store.delete_parents_by_source(source)
        except Exception:
            logger.exception("入库补偿未完成，重试将重新清理来源 %s", source)
        raise
    return len(leaves)


def search(query: str, top_k: int = 5) -> list[dict]:
    """纯向量检索（不重排、不合并），返回 [{id, text, source, parent_id, score}]，score 是余弦相似度。"""
    return search_by_text(query, top_k)


def search_by_text(text: str, top_k: int = 5) -> list[dict]:
    """用任意文本的向量检索（HyDE 用「假设文档」的向量来搜）。"""
    client = get_client()
    query_vector = embedding_model.embed_query(text)
    results = client.search(
        collection_name=COLLECTION_NAME,
        data=[query_vector],
        # 必须显式指定 anns_field：集合有两个向量字段，不指定 Milvus 无法推断搜哪个
        anns_field="vector",
        search_params=_DENSE_PARAMS,
        limit=top_k,
        output_fields=_OUTPUT_FIELDS,
        consistency_level="Strong",
        timeout=20,
    )
    return [_row_to_hit(hit, score=hit["distance"]) for hit in results[0]]


def search_sparse(query: str, top_k: int = 5) -> list[dict]:
    """只走 BM25 稀疏通道（不融合、不重排、不合并），与 search() 配对做通道对比；返回的 score 恒为 None（BM25 分不是余弦相似度）。"""
    client = get_client()
    results = client.search(
        collection_name=COLLECTION_NAME,
        data=[query],
        anns_field="sparse",
        search_params=_SPARSE_PARAMS,
        limit=top_k,
        output_fields=_OUTPUT_FIELDS,
    )
    return [_row_to_hit(hit, score=None) for hit in results[0]]


def search_with_rerank(
    query: str,
    top_k: int = 5,
    recall_n: int = 20,
    *,
    max_per_source: int = MAX_PER_SOURCE,
) -> list[dict]:
    """先宽召回再精重排（纯向量通道）：召回 recall_n 条 → reranker 逐条打分 → 取前 top_k；返回同时带 score 与 rerank_score 便于对比。"""
    candidates = search(query, top_k=recall_n)
    if not candidates:
        return []
    return _finish(query, candidates, top_k, max_per_source=max_per_source)


def _row_to_hit(hit: dict, score: float | None) -> dict:
    """把 Milvus 命中行统一成项目 hit 结构；score 允许 None（纯关键词命中的没有余弦分，记 None 而非 0）。"""
    entity = hit.get("entity", hit)
    return {
        "id": str(entity.get("id", "")),
        "chunk_id": entity.get("chunk_id", ""),
        "text": entity.get("text", ""),
        "source": entity.get("source", ""),
        "parent_id": entity.get("parent_id", ""),
        "score": score,
        "page_start":int(entity.get("page_start") or 0),
        "page_end":int(entity.get("page_end") or 0),
    }


def _chunk_levels(hits: list[dict]) -> list[int]:
    """这批块落在切分层级的第几层；层级从 chunk_id 读出（形如 {doc}-L3-7），不写死 3，改层级数也不会报错层。"""
    levels = set()
    for h in hits:
        m = re.search(r"-L(\d+)-", str(h.get("chunk_id") or ""))
        if m:
            levels.add(int(m.group(1)))
    return sorted(levels)


def _merge_rank_score_into(target: dict, source: dict) -> None:
    """把被合并块的分数并到父块，取两者较大值（不取平均：平均会被组内弱相关块拖低）。"""
    incoming = source.get("score")
    if incoming is None:
        return
    existing = target.get("score")
    target["score"] = incoming if existing is None else max(float(existing), incoming)


def _merge_to_parent_level(
    hits: list[dict], threshold: int
) -> tuple[list[dict], int]:
    """把命中同一父块的一组块替换成父块，返回 (新列表, 被替换掉的块数)；只处理 parent_id 非空的块（页级块无兄弟不参与合并）。"""
    groups: dict[str, list[dict]] = {}
    for h in hits:
        pid = (h.get("parent_id") or "").strip()
        if pid:
            groups.setdefault(pid, []).append(h)

    merge_ids = [pid for pid, kids in groups.items() if len(kids) >= threshold]
    if not merge_ids:
        return hits, 0

    parents = document_store.get_parents(merge_ids)

    out: list[dict] = []
    slot: dict[str, int] = {}  # 父块 id → 它在 out 里的位置
    replaced = 0
    for h in hits:
        pid = (h.get("parent_id") or "").strip()
        parent = parents.get(pid)
        if not parent:
            out.append(h)  # 不够阈值、或父块没查到 → 原样留下，不强行放大
            continue

        if pid in slot:
            _merge_rank_score_into(out[slot[pid]], h)
            replaced += 1
            continue

        parent_hit = {
            "id": pid,
            "chunk_id": pid,  # 合并后这条的身份就是这个父块
            "text": parent["text"],
            "source": h["source"],
            # 指向**父块的父块**：这样第二跳（L2→L1）能接着往上走
            "parent_id": parent["parent_id"],
            "score": h.get("score"),
            "merged": True,
            "merged_child_count": len(groups[pid]),
            "page_start":parent.get("page_start",0),
            "page_end":parent.get("page_end",0),
        }
        slot[pid] = len(out)
        out.append(parent_hit)
        replaced += 1
    return out, replaced


def _auto_merge(
    hits: list[dict],
    *,
    trace: dict | None = None,
    on_stage: OnStage | None = None,
) -> list[dict]:
    """两跳合并 L3→L2 再 L2→L1（每级凑够 MERGE_MIN_HITS 才并，不一步跳到最大块）；合并不重排，只换内容不动次序。"""
    hits, n1 = _merge_to_parent_level(hits, MERGE_MIN_HITS)
    hits, n2 = _merge_to_parent_level(hits, MERGE_MIN_HITS)
    stats = {
        "auto_merge_enabled": True,
        "auto_merge_threshold": MERGE_MIN_HITS,
        "auto_merge_replaced_chunks": n1 + n2,
        "auto_merge_steps": int(n1 > 0) + int(n2 > 0),
        "post_merge_candidate_count": len(hits),
    }
    if trace is not None:
        trace.update(stats)
    if on_stage is not None:
        on_stage("merge", stats)
    return hits


def _diversify_hits(
    hits: list[dict], top_k: int, max_per_source: int = MAX_PER_SOURCE
) -> list[dict]:
    """限制同一来源占满 top-k（先按序选，达单来源上限后优先补来源数更少的，不够再回填同源），保持相关性排序下的来源多样性。"""
    if top_k <= 0 or max_per_source <= 0:
        return list(hits[: max(top_k, 0)])

    selected: list[dict] = []
    deferred: list[tuple[int, dict]] = []
    counts: dict[str, int] = {}

    for index, hit in enumerate(hits):
        source = str(hit.get("source") or "")
        if counts.get(source, 0) < max_per_source:
            selected.append(hit)
            counts[source] = counts.get(source, 0) + 1
        else:
            deferred.append((index, hit))

    while deferred and len(selected) < top_k:
        # 优先补当前来源数最少的候选，再按原始顺序取，避免低分同源块抢位。
        pick_index = min(
            range(len(deferred)),
            key=lambda i: (
                counts.get(str(deferred[i][1].get("source") or ""), 0),
                deferred[i][0],
            ),
        )
        _, hit = deferred.pop(pick_index)
        source = str(hit.get("source") or "")
        selected.append(hit)
        counts[source] = counts.get(source, 0) + 1

    return selected[:top_k]


def _finish(
    query: str,
    hits: list[dict],
    top_k: int,
    image_boost: float = 0.0,
    trace: dict | None = None,
    on_stage: OnStage | None = None,
    max_per_source: int = MAX_PER_SOURCE,
) -> list[dict]:
    """收尾：重排打分 → 图片块加分 → 按分降序取 top_k（加分在重排之后才有可比量纲）；重排载荷有界、超出的按原序留在后面，重排失败降级保留融合顺序并把原因写进 trace。"""
    if not hits:
        return []

    head = hits[:RERANK_CANDIDATE_LIMIT]
    tail = hits[RERANK_CANDIDATE_LIMIT:]
    candidates: list[dict] = []
    payload: list[str] = []
    used = 0
    for hit in head:
        if used >= RERANK_TOTAL_CHAR_LIMIT:
            break
        text = hit["text"][:RERANK_DOC_CHAR_LIMIT]
        text = text[: RERANK_TOTAL_CHAR_LIMIT - used]
        candidates.append(hit)
        payload.append(text)
        used += len(text)
    unscored = head[len(candidates):]  # 载荷装不下、没送去打分的

    stats = {
        "rerank_enabled": True,
        "rerank_candidate_count": len(candidates),
        "rerank_payload_characters": used,
        "rerank_truncated_document_count": sum(
            1 for h, t in zip(candidates, payload) if len(t) < len(h["text"])
        ),
    }
    if trace is not None:
        trace.update(stats)

    # rerank 阶段帧只 emit 一次，且必须在重排调用结束后发（放 finally，成功/降级各一次），否则标签与耗时都会错位
    try:
        rerank_scores = rerank(query, payload)
    except Exception as exc:
        # 降级：保持融合顺序并留痕（否则调用方误以为在用重排）；也不再加图片加分（定义在重排分量纲上）
        if trace is not None:
            trace.update(
                {
                    "rerank_applied": False,
                    "rerank_fallback_applied": True,
                    "rerank_error_code": type(exc).__name__,
                    "rerank_error_message": str(exc)[:200],
                    "rerank_threshold_applied": False,
                }
            )
        selected = _diversify_hits(head + tail, top_k, max_per_source)
        if trace is not None:
            trace.update({
                "source_diversity_limit": max_per_source,
                "source_diversity_applied": True,
                "source_diversity_unique_sources": len(
                    {str(h.get("source") or "") for h in selected}
                ),
            })
        return selected

    finally:
        if on_stage is not None:
            on_stage("rerank", stats)

    for hit, rs in zip(candidates, rerank_scores):
        hit["rerank_score"] = rs
        if image_boost and "图片识别" in hit["text"]:
            hit["rerank_score"] += image_boost
    candidates.sort(key=lambda h: h["rerank_score"], reverse=True)
    if trace is not None:
        trace["rerank_applied"] = True
        trace["rerank_fallback_applied"] = False
    selected = _diversify_hits(candidates + unscored + tail, top_k, max_per_source)
    if trace is not None:
        trace.update({
            "source_diversity_limit": max_per_source,
            "source_diversity_applied": True,
            "source_diversity_unique_sources": len(
                    {str(h.get("source") or "") for h in selected}
                ),
        })
    return selected


def search_hybrid(
    query: str,
    top_k: int = 5,
    recall_n: int = 20,
    *,
    trace: dict | None = None,
    on_stage: OnStage | None = None,
    mode: str = "hybrid",
    auto_merge: bool = True,
    max_per_source: int = MAX_PER_SOURCE,
    include_scores: bool = False,
    dense_text: str | None = None,
) -> list[dict]:
    """混合检索：Milvus BM25 + 向量双路召回，RRF 融合 → 父块合并 → 重排；返回 [{text, source, id, score, rerank_score}]（score 为余弦分、纯关键词命中为 None）；mode 是管线对外名字，写进 trace 供界面显示。"""
    leaves = _hybrid_recall(query, recall_n, dense_text=dense_text, include_scores=include_scores)
    if not leaves:
        if trace is not None:
            trace["retrieval_empty"] = True
        # 空结果也必须 emit：否则界面从「提问」直接跳「回答」，看着像管线崩了而不是库里没内容
        if on_stage is not None:
            on_stage("recall", {"recall_count": 0, "retrieval_empty": True})
        return []
    stats = {
        "retrieval_mode": mode,
        "recall_count": len(leaves),
        "recall_levels": _chunk_levels(leaves),
        "retrieval_empty": False,
    }
    if trace is not None:
        trace.update(stats)
    if on_stage is not None:
        on_stage("recall", stats)
    merged = _maybe_merge(leaves, auto_merge, trace, on_stage)
    return _finish(
        query,
        merged,
        top_k,
        _visual_query_boost(query),
        trace,
        on_stage,
        max_per_source=max_per_source,
    )


def _maybe_merge(
    leaves: list[dict],
    auto_merge: bool,
    trace: dict | None,
    on_stage: OnStage | None,
) -> list[dict]:
    """按开关决定要不要做父块合并（默认开，开关只为 A/B 测试）；关掉时 trace 写 auto_merge_enabled: False（字段缺失和「关了」不是一回事）。"""
    if auto_merge:
        return _auto_merge(leaves, trace=trace, on_stage=on_stage)
    if trace is not None:
        trace["auto_merge_enabled"] = False
    return leaves


def _hybrid_recall(
    query: str, recall_n: int, dense_text: str | None = None, *, include_scores: bool = False
) -> list[dict]:
    """Milvus 原生混合检索：稠密 + BM25 稀疏两路 RRF 融合；dense_text 给稠密通道用（HyDE 传假设文档），稀疏通道永远用原问题（关键词要精确匹配）。"""
    client = get_client()
    query_vector = embedding_model.embed_query(dense_text or query)
    results = client.hybrid_search(
        collection_name=COLLECTION_NAME,
        reqs=[
            AnnSearchRequest(
                data=[query_vector],
                anns_field="vector",
                param=_DENSE_PARAMS,
                limit=recall_n,
            ),
            AnnSearchRequest(
                data=[query],
                anns_field="sparse",
                param=_SPARSE_PARAMS,
                limit=recall_n,
            ),
        ],
        ranker=RRFRanker(RRF_K),
        limit=recall_n,
        output_fields=_OUTPUT_FIELDS,
    )
    cosine_of = _cosine_scores(query_vector, recall_n, client=client) if include_scores else {}
    return [
        _row_to_hit(hit, score=cosine_of.get(hit["entity"]["text"]))
        for hit in results[0]
    ]


def _cosine_scores(query_vector: list[float], limit: int, *, client=None) -> dict[str, float]:
    """单独跑一次稠密检索，返回 {文本: 余弦相似度}（hybrid_search 的 distance 是 RRF 融合分不是余弦）；查不到的候选记 None 不记 0。"""
    client = client or get_client()
    results = client.search(
        collection_name=COLLECTION_NAME,
        data=[query_vector],
        anns_field="vector",  # 集合有两个向量字段，必须指明（同 search_by_text）
        search_params=_DENSE_PARAMS,
        limit=limit,
        output_fields=["text"],
        consistency_level="Strong",
        timeout=20,
    )
    return {hit["entity"]["text"]: hit["distance"] for hit in results[0]}


# 视觉/图纸类查询关键词：命中任一 → 给「图片识别」块加分，优先召回原理图/扫描件描述
VISUAL_KEYWORDS = (
    "原理图", "电路图", "接线", "引脚", "框图", "连接", "连线",
    "布局", "硬件", "layout", "schematic", "diagram", "wiring", "pcb",
)


def _visual_query_boost(query: str) -> float:
    """判断查询是不是「想看图纸/连接关系」的视觉类问题，是则返回 0.15 加分（足够前移又不盖过高相关文本），否则 0。"""
    q = query.lower()
    return 0.15 if any(k in q for k in VISUAL_KEYWORDS) else 0.0


async def search_hybrid_hyde(
    question: str, top_k: int = 5, recall_n: int = 20, *,
    trace: dict | None = None, on_stage: OnStage | None = None,
    auto_merge: bool = True, max_per_source: int = MAX_PER_SOURCE,
    include_scores: bool = False,
) -> list[dict]:
    """生成假设文档后在线程中复用混合检索，避免阻塞事件循环。"""
    from embkb.retrieval.hyde import generate_hypothetical_document

    hyde_doc = await generate_hypothetical_document(question)
    if on_stage is not None:
        on_stage("enhance", {"label": "假设文档", "query": hyde_doc})
    return await asyncio.to_thread(
        search_hybrid, question, top_k, recall_n, trace=trace, on_stage=on_stage,
        mode="hybrid_hyde", dense_text=hyde_doc, auto_merge=auto_merge,
        max_per_source=max_per_source, include_scores=include_scores,
    )


def count_chunks() -> int:
    """返回当前向量库里已存的叶块数量；用 count(*) 真实查询（get_collection_stats 的 row_count 删除/重建后可能返回陈旧值）。"""
    client = get_client()
    res = client.query(
        collection_name=COLLECTION_NAME,
        filter=f"id >= 0",
        output_fields=["count(*)"],
        consistency_level="Strong",
        timeout=20,
    )
    return res[0]["count(*)"] if res else 0


def delete_by_source(source: str) -> int:
    """删除指定来源文档的所有叶块；父块在 SQLite，调用方还要调 document_store.delete_parents_by_source() 一起清。"""
    client = get_client()
    # 文件名里的引号/反斜杠要转义，否则会破坏 Milvus 的过滤表达式
    escaped = source.replace("\\", "\\\\").replace('"', '\\"')
    res = client.delete(
        collection_name=COLLECTION_NAME,
        filter=f'source == "{escaped}"',  # 条件表达式：source 字段等于这个文件名
    )
    # 返回删除条数：pymilvus 有的版本返回 dict（含 delete_count），有的返回 list
    if isinstance(res, dict):
        return res.get("delete_count", 0)
    return len(res) if res else 0


def clear_collection() -> int:
    """清空集合并使准备状态失效，下次访问重建空集合。"""
    global _ready_client
    with _client_lock:
        client = get_client()
        n = count_chunks()
        client.drop_collection(collection_name=COLLECTION_NAME)
        _ready_client = None
        return n
