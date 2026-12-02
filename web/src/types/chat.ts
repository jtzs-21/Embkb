/**
 * 聊天的数据模型。
 *
 * 从 SuperMew 的 types/chat.ts 裁剪而来：**保留组件要读的字段，
 * 去掉我们没有后端支撑的**——
 *   Run / Event / Artifact / HITL / Skill / Document Version 全部删掉，
 *   那些字段在我们的后端不存在。留着它们只会让组件去读永远为空的属性。
 *
 * 被保留的字段（isThinking、ragSteps、ragTrace）都是我们**填得出来**的：
 *   ragSteps ← 检索阶段事件（/api/rag/ask/stream 推过来的 step 帧）
 *   ragTrace ← 后端检索管线自己算的 trace（/api/rag/ask 与 /debug 都返回）
 */

/** 一条证据片段。对应我们后端 Citation，字段名沿用他的——组件按这个读。 */
export interface RetrievedChunk {
  citation_id?: number | null;
  filename: string;
  page_start?: number | null;
  page_end?: number | null;
  source_url?: string | null;
  source_revision?: string | null;
  source_section?: string | null;
  /** 有界预览（后端截到 240 字），列表默认显示这个 */
  snippet?: string;
  /** 完整原文，点「展开全文」时显示。和 snippet 是两个字段，不是一回事 */
  text?: string;
  /**
   * 重排分。**可能为 null**：重排降级时分数未知。
   * 界面上要显示「—」而不是 0.0000——0 是合法的重排分。
   */
  rerank_score?: number | null;
  /** 向量相似度。只被关键词命中的片段没有，为 null */
  cosine?: number | null;
  merged?: boolean;
  merged_child_count?: number;
  chunk_id?: string;
  text_length?: number;
}

/**
 * 检索过程读数。片段列表看不出「这次重排其实没跑成」，但 trace 里写着。
 * 字段名沿用 SuperMew 的，这样组件里的读数代码不用改。
 */
export interface RagTraceFields {
  queue_wait_ms?: number;
  usage?: {
    model_requests?: number;
    embedding_requests?: number;
    rerank_requests?: number;
    web_requests?: number;
    model_input_tokens?: number | null;
    model_output_tokens?: number | null;
    model_usage_complete?: boolean;
  };
  tool_used?: boolean;
  query?: string;
  /**
   * 带指代的追问被补全后的检索用问题（`rag/grading.py` 的 `condense_question`）。
   * **只在真的改写过时才存在**——没有上文、或问题本来就独立时，字段整个不出现。
   * 有了它才解释得清"我明明问的是『它』，怎么去查 STM32F103 了"。
   */
  condensed_query?: string;
  retrieval_mode?: string;
  recall_count?: number | null;
  candidate_count?: number | null;
  retrieval_top_k?: number;
  retrieved_chunks?: RetrievedChunk[];
  auto_merge_enabled?: boolean | null;
  auto_merge_applied?: boolean | null;
  auto_merge_threshold?: number;
  auto_merge_replaced_chunks?: number;
  auto_merge_steps?: number;
  post_merge_candidate_count?: number | null;
  rerank_enabled?: boolean | null;
  rerank_applied?: boolean | null;
  rerank_fallback_applied?: boolean | null;
  rerank_error_code?: string;
  rerank_candidate_count?: number;
  rerank_payload_characters?: number;
  rerank_truncated_document_count?: number;
  rerank_threshold_applied?: boolean | null;
  retrieval_empty?: boolean;
  /**
   * 判定读数（`rag/grading.py` 跑出来的）。**字段不存在 ≠ 值为 none**：
   * 复杂问题被转去 agentic 就没走到证据评分那一步，寒暄更是两步都不跑。
   * 组件按字段存在与否决定要不要显示那一行，所以后端也不会塞默认值。
   */
  complexity?: 'simple' | 'complex';
  complexity_reason?: string;
  needs_clarification?: boolean;
  missing_information?: string[];
  evidence_relevance?: 'none' | 'weak' | 'strong';
  evidence_answerability?: 'none' | 'partial' | 'sufficient';
  evidence_confidence?: number;
  evidence_reason?: string;
  /**
   * 后端返回的 trace 就是`search_hybrid` 一路 `trace.update()` 出来的普通 dict，
   * 键是它写什么就有什么。上面这些是**组件读得到的**那几个，列出来是为了
   * 有补全和类型检查；这条索引签名是为了让后端的整个 dict 能原样存进来——
   * 不然每加一个读数都要在两边各改一次。
   */
  [k: string]: unknown;
}

export type RagTrace = RagTraceFields;

/** 思考轨迹里的一步。对应 SuperMew 的 RagStep。 */
export interface RagStep {
  label: string;
  /**
   * **emoji，不是 Font Awesome 的 class**。
   *
   * 原先这里存的是 `fa-solid fa-magnifying-glass` 这种 class，模板里写成
   * `<i :class="step.icon">`。改成 emoji 之后**必须**同步改成
   * `<span>{{ step.icon }}</span>`——`<i class="🔍">` 渲染出来是个
   * class 属性是乱码的空元素，也就是"图标整列空白"，而且不报错。
   */
  icon?: string;
  detail?: string;
  /** 自请求开始（毫秒）。后端在真正发生的那一刻取的时间戳，不是前端估算的 */
  elapsed_ms?: number;
  stage_elapsed_ms?: number;
}

export interface Message {
  id?: number;
  text: string;
  isUser: boolean;
  isThinking?: boolean;
  thinkingStartedAt?: number;
  ragTrace?: RagTrace | null;
  ragSteps?: RagStep[];
  /**
   * 本轮状态："answer" | "no_knowledge" | "clarify"（请求补充条件）。
   *
   * 后端评了证据、判定不够时**不生成**，直接回一句固定拒答文案，
   * 这时引用区要收起、时间线不能再补「回答」那一步。不留这个字段的话，
   * 「拒答」和「答了但说没找到」在界面上长得一模一样。
   */
  verdict?: string;
  isError?: boolean;
}
