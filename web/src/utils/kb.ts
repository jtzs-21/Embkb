/**
 * 后端接口封装。
 *
 * 这是**我们自己的**接口层——和 SuperMew 那套 Thread/Run/Event 完全是两回事，
 * 所以它没有从那边抄，是照我们后端的实际形状写的：
 *   POST /api/rag/ask        非流式问答，返回答案 + 引用 + 检索过程读数
 *   POST /api/rag/ask/stream SSE 流式问答：阶段事件 + 逐 token + 收尾载荷
 *   POST /api/chat/stream    SSE 流式对话
 *   POST /api/agent/chat     Agent 流式对话
 * 都是「一问一答」，没有 durable run、没有断线重放。只有 rag/ask/stream
 * 会在生成之前先推阶段事件，其余几个是一次性生成器，没有阶段可言。
 */

import type { RagStep, RagTraceFields } from '@/types/chat'

export type KbScope = 'general' | 'stm32f103c8t6-can'

export interface ChipCitation {
  source: string
  source_revision: string
  source_section: string
  source_url: string
  page_start: number
  text: string
}

export interface ChipCatalog {
  device: string
  version: string
  documents: { kind: string; title: string; version: string; url: string; member?: string; sha256?: string }[]
  silicon_revisions: Record<string, string>
  registers: string[]
}

export interface ChipRegister {
  name: string
  address: string
  offset: string
  reset: string
  fields: { name: string; bit: number; width: number; reset: number; value: number | null }[]
  source: ChipCitation
  errata: ChipCitation | null
}

export interface CanObservation {
  value: number
  origin: 'observed' | 'configured'
  excerpt: string
}

export interface CanDiagnosis {
  observations: Record<string, CanObservation>
  confirmed: (CanObservation & { label: string })[]
  configured: (CanObservation & { label: string })[]
  candidates: { text: string; citations: number[] }[]
  next_steps: { text: string; citations: number[] }[]
  citations: (ChipCitation & { citation_id: number })[]
}

export interface Citation {
  citation_id?: number | null
  source: string
  page_start?: number | null
  page_end?: number | null
  source_url?: string | null
  source_revision?: string | null
  source_section?: string | null
  snippet: string
  text: string
  /** 重排分。**可能是 null**：重排降级时分数未知，不是 0 分 */
  score: number | null
  merged: boolean
  merged_child_count: number
  text_length: number
}

/**
 * 一次检索的过程读数：召回多少、合并替掉几块、重排有没有真跑成。
 *
 * **这是过程不是结果**——光看片段列表看不出「这次重排其实失败了」，
 * 但 trace 里写着 `rerank_fallback_applied`。
 *
 * 问答（AskResponse）和调试（DebugResponse）两条路返回的是同一个东西，
 * 所以只有一个类型，不按用途各起一个名字。
 */
export interface RetrievalTrace {
  queue_wait_ms?: number
  usage?: RagTraceFields['usage']
  retrieval_mode?: string
  recall_count?: number
  retrieval_empty?: boolean
  auto_merge_replaced_chunks?: number
  auto_merge_steps?: number
  post_merge_candidate_count?: number
  rerank_applied?: boolean
  rerank_fallback_applied?: boolean
  rerank_candidate_count?: number
  rerank_error_code?: string
  rerank_payload_characters?: number
  [k: string]: unknown
}

export interface AskResponse {
  answer: string
  sources: string[]
  citations: Citation[]
  trace?: RetrievalTrace | null
}

export interface SmartAskResponse {
  answer: string
  route: 'simple' | 'complex'
}

export interface AskOptions {
  scope?: Exclude<KbScope, 'general'>
  top_k?: number
  allow_web?: boolean
  use_transform?: boolean
  use_hyde?: boolean
  use_stepback?: boolean
  /** 会话ID。带上就会记进历史、并把上文当上下文；不带就是一问一答 */
  session_id?: string
}

export interface CanTimingInput {
  pclk1_hz: number
  bitrate_hz: number
  sample_point_pct: number
  sjw: number
  max_bitrate_error_ppm: number
}

export interface CanTimingCandidate {
  prescaler: number
  bs1: number
  bs2: number
  sjw: number
  total_tq: number
  bitrate_hz: number
  bitrate_error_ppm: number
  sample_point_pct: number
  sample_error_pp: number
  can_btr: string
}

export interface CanTimingResult {
  match_count: number
  candidates: CanTimingCandidate[]
  closest: CanTimingCandidate | null
  citations: Citation[]
}

async function readError(resp: Response): Promise<string> {
  try {
    const j = await resp.json()
    if (Array.isArray(j.detail)) return j.detail[0]?.msg || `HTTP ${resp.status}`
    return j.message || j.detail || `HTTP ${resp.status}`
  } catch {
    return `HTTP ${resp.status}`
  }
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const resp = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!resp.ok) throw new Error(await readError(resp))
  return resp.json()
}

export const calculateCanTiming = (input: CanTimingInput) =>
  postJson<CanTimingResult>('/api/rag/can/timing', input)

export const diagnoseCan = (text: string, observations?: Record<string, CanObservation>) =>
  postJson<CanDiagnosis>('/api/rag/can/diagnose', { text, observations })

async function get<T>(url: string): Promise<T> {
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(await readError(resp))
  return resp.json()
}

export const getCanChip = () => get<ChipCatalog>('/api/rag/can/chip')
export const getCanRegister = (name: string, value?: number) => {
  const query = new URLSearchParams({ name })
  if (value !== undefined) query.set('value', String(value))
  return get<ChipRegister>('/api/rag/can/register?' + query)
}

export interface ImpactLocation {
  title: string
  start: number
  end: number
  visual_only: boolean
  preview: string
}

interface ImpactVersion {
  filename: string
  sha256: string
  unit: 'page' | 'line'
  sections: number
  visual_only: number
}

export interface ImpactReport {
  source: string
  baseline: ImpactVersion
  candidate: ImpactVersion
  changes: { id: string; kind: 'replace' | 'insert' | 'delete'; before: ImpactLocation[]; after: ImpactLocation[] }[]
  history: { session_id: string; question: string; citation: number | null; change_ids: string[]; match: 'located' | 'source_only' }[]
  history_limited: boolean
  cases: { id: string; question: string; change_ids: string[] }[]
}

export interface ImpactRerun {
  answer: string
  first_answer_ms: number | null
  hits: { source: string; source_section: string; text: string; page_start?: number }[]
  judgment: { behavior_matches: boolean; answer_correct: boolean; grounded: boolean; citation_supported: boolean; reason: string } | null
}

interface IndexVersions {
  active: string
  versions: { generation: string; source_generation: string | null; status: string | null; created_at: string | null }[]
}

async function impactRequest<T>(action: string, form: FormData): Promise<T> {
  const response = await fetch('/api/rag/impact/' + action, { method: 'POST', body: form })
  if (!response.ok) throw new Error(await readError(response))
  return response.json()
}

export const getImpactIndexes = () => get<IndexVersions>('/api/rag/impact/indexes')
export const compareImpact = (form: FormData) => impactRequest<ImpactReport>('compare', form)
export const rerunImpactCase = (form: FormData) => impactRequest<ImpactRerun>('rerun', form)

interface LabPassage {
  source: string
  source_section?: string
  text: string
  page_start?: number
  score?: number | null
  rerank_score?: number | null
  citation_id?: number
}

export interface LabArm {
  method: string
  label: string
  error?: string
  trace: RetrievalTrace
  answer?: string
  verdict?: string
  first_answer_ms?: number | null
  retrieval_ms?: number
  complete_ms?: number
  retrieved?: LabPassage[]
  evidence?: LabPassage[]
  retrieval_metrics?: Record<string, number | null>
  fact_coverage?: { total: number; graded: number; covered: number; facts: {
    fact: string; status: 'covered' | 'missing' | 'contradicted' | 'ungraded'
  }[] } | null
}

export interface LabRun {
  case_id: string
  question: string
  query: string
  top_k: number
  expected_behavior: string
  dataset_version: string
  index_generation: string
  collection: string
  model: string
  baseline: LabArm
  variant: LabArm
}

interface LabCatalog {
  dataset_version: string
  methods: { id: string; label: string }[]
  cases: { id: string; question: string; domain: string; category: string; expected_behavior: string; prior_failed: boolean }[]
}

export const getLabCases = () => get<LabCatalog>('/api/rag/experiments/cases')
export const compareLab = (case_id: string, variant: string, top_k: number) =>
  postJson<LabRun>('/api/rag/experiments/compare', { case_id, variant, top_k })

async function delJson<T = unknown>(url: string): Promise<T> {
  const resp = await fetch(url, { method: 'DELETE' })
  if (!resp.ok) throw new Error(await readError(resp))
  return resp.json()
}

/* ---- 会话 ID：各条路径各记各的，存在 localStorage ---- */

export function getSessionId(kind: string): string {
  const key = `embkb.session.${kind}`
  let id = localStorage.getItem(key)
  if (!id) {
    id = `${kind}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
    localStorage.setItem(key, id)
  }
  return id
}

/**
 * 看某个 kind 现在存着的会话 id，**没有就返回 null**（不会顺手造一个）。
 *
 * 和 `getSessionId` 的区别就在这一步：那个是"要用会话了，没有就现造一个"，
 * 这个是"这台机器上说过话吗"。刷新后拉历史用后者——刚打开页面的新用户
 * 不该为了一个**必然 404** 的请求去问后端。
 */
export function peekSessionId(kind: string): string | null {
  return localStorage.getItem(`embkb.session.${kind}`)
}

export function resetSessionId(kind: string): string {
  const key = `embkb.session.${kind}`
  const id = `${kind}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
  localStorage.setItem(key, id)
  return id
}

/**
 * 把某个 kind 的会话 id 直接指到指定的那一条（从历史里恢复时用）。
 *
 * **恢复的顺序只能是「先 set 再切导航」**：`switchMode` 每次切导航都会重算
 * `threadId = getSessionId(kind)`，先切过去的话刚恢复的 id 当场被冲掉，
 * 屏幕上恢复了旧对话、发出去的却是新会话。
 */
export function setSessionId(kind: string, id: string): void {
  localStorage.setItem(`embkb.session.${kind}`, id)
}

/* ---- 历史记录 ---- */

export interface SessionInfo {
  session_id: string
  /** 最近一轮的提问（不是第一轮，见后端 core/memory.py 的说明） */
  title: string
  /** Unix 秒。**可能是 null**：后端拿不到时给 null，界面不显示时间，不编一个 */
  updated_at: number | null
  message_count: number
  kind: string
}

export interface SessionListResponse {
  sessions: SessionInfo[]
  total: number
  /**
   * 记忆后端："redis"（重启还在）或 "memory"（进程内，重启就没了）。
   *
   * 前端要读它——不读的话，Redis 没起时页面上照旧写"重启也不会丢"，
   * 而那是假的。
   */
  backend: string
}

export interface SessionMessage {
  role: string
  text: string
  replay?: {
    citations: Citation[]
    steps: RagStep[]
    trace: RetrievalTrace
    verdict: string
  }
}

export interface SessionDetailResponse {
  session_id: string
  title: string
  messages: SessionMessage[]
}

export const listSessions = () => get<SessionListResponse>('/api/chat/sessions')
export const getSession = (id: string) =>
  get<SessionDetailResponse>(`/api/chat/sessions/${encodeURIComponent(id)}`)

/* ---- 问答 ---- */

export const ragAsk = (question: string, o: AskOptions = {}) =>
  postJson<AskResponse>('/api/rag/ask', { question, top_k: 5, ...o })

export const ragAskSmart = (question: string, o: AskOptions = {}) =>
  postJson<SmartAskResponse>('/api/rag/ask_smart', { question, top_k: 5, ...o })

/**
 * 流式问答：检索走到哪一站报哪一站，答案逐 token 出。
 *
 * 和 `ragAsk` 的区别不在内容多寡，在**什么时候给**：`ragAsk` 要等全流程
 * 跑完才吐第一个字，期间界面无话可说。
 */
export const ragAskStream = (question: string, h: StreamHandlers, o: AskOptions = {}) =>
  streamSSE('/api/rag/ask/stream', { question, top_k: 5, ...o }, h)

export const clearMemory = (sessionId: string) =>
  delJson(`/api/chat/memory/${encodeURIComponent(sessionId)}`).then(() => undefined)

/* ---- 流式：SSE 的逐帧解析 ---- */

export interface StreamHandlers {
  onToken: (t: string) => void
  onError: (e: string) => void
  onDone: () => void
  /**
   * 管线走到某一站了。**目前只有 RAG 流式问答会发**——
   * chat / agent 那两个后端是一次性生成器，没有阶段可言。
   * 所以是可选的：其余几条路径不传也不会挂。
   *
   * 参数有两种形状，**两种都要收**：
   * - 对象 `RagStep`：新协议。图标/文案/耗时都由后端给（它才知道
   *   "20 条候选"和"已送入重排"分别是什么意思）。
   * - 字符串 key：旧协议。万一前端更新落后于后端，退化成旧行为，
   *   而不是渲染出 `[object Object]`。
   */
  onStep?: (step: RagStep | string, detail?: string) => void
  /** 收尾帧：引用 + 检索过程读数 + 拒答与否。同样只有 RAG 流式问答会发。 */
  onResult?: (r: AskStreamResult) => void
}

/** RAG 流式问答的收尾载荷，字段和 /api/rag/ask 的响应一致。 */
export interface AskStreamResult {
  answer: string
  sources: string[]
  citations: Citation[]
  trace: RetrievalTrace | null
  /** "answer" | "no_knowledge" | "clarify"。老后端不发时为 undefined，按 answer 处理 */
  verdict?: string
}

/** 读取 SSE，并以 40ms 批次更新正文，终态之前立即刷新缓冲。 */
export function streamSSE(url: string, body: unknown, h: StreamHandlers): () => void {
  const ctrl = new AbortController()
  let pending = ''
  let timer: ReturnType<typeof setTimeout> | undefined
  let ended = false
  const flush = () => {
    if (timer !== undefined) clearTimeout(timer)
    timer = undefined
    if (pending) {
      const text = pending
      pending = ''
      h.onToken(text)
    }
  }
  const done = () => {
    if (ended) return
    flush()
    ended = true
    h.onDone()
  }
  const error = (message: string) => {
    if (ended) return
    flush()
    ended = true
    ctrl.abort()
    h.onError(message)
  }
  const dispatch = (frame: string) => {
    if (ended) return
    const data = frame.split(/\r?\n/).filter(line => line.startsWith('data:'))
      .map(line => line.slice(5).trimStart()).join('\n')
    if (!data) return
    const parsed = JSON.parse(data)
    if (parsed.error) error(String(parsed.error))
    else if (parsed.content) {
      pending += parsed.content
      if (timer === undefined) timer = setTimeout(flush, 40)
    } else if (parsed.step) {
      flush()
      if (typeof parsed.step === 'string') h.onStep?.(parsed.step, parsed.detail ?? '')
      else h.onStep?.(parsed.step as RagStep)
    } else if (parsed.result) {
      flush()
      h.onResult?.(parsed.result)
    }
  }

  void (async () => {
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
    try {
      const resp = await fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body), signal: ctrl.signal,
      })
      if (!resp.ok) throw new Error(await readError(resp))
      reader = resp.body?.getReader()
      if (!reader) throw new Error('响应没有可读的流')
      const decoder = new TextDecoder()
      let buffer = ''
      for (;;) {
        const { value, done: complete } = await reader.read()
        if (ended) return
        buffer += complete ? decoder.decode() : decoder.decode(value, { stream: true })
        let match: RegExpExecArray | null
        while ((match = /\r?\n\r?\n/.exec(buffer)) !== null) {
          const frame = buffer.slice(0, match.index)
          buffer = buffer.slice(match.index + match[0].length)
          dispatch(frame)
          if (ended) return
        }
        if (buffer.length > 2 * 1024 * 1024) throw new Error('流式事件超过大小上限')
        if (complete) {
          if (buffer.trim()) dispatch(buffer)
          break
        }
      }
      done()
    } catch (e: unknown) {
      if (ctrl.signal.aborted) done()
      else error(e instanceof Error ? e.message : String(e))
    } finally {
      if (timer !== undefined) clearTimeout(timer)
      if (reader) {
        await reader.cancel().catch(() => undefined)
        reader.releaseLock()
      }
    }
  })()
  return () => { ctrl.abort(); done() }
}

export const chatStream = (message: string, sessionId: string, h: StreamHandlers) =>
  streamSSE('/api/chat/stream', { message, session_id: sessionId }, h)

export const agentChat = (message: string, sessionId: string, h: StreamHandlers) =>
  streamSSE('/api/agent/chat', { message, session_id: sessionId }, h)

export const chatDify = (message: string, sessionId: string, h: StreamHandlers) =>
  streamSSE('/api/chat/dify', { message, session_id: sessionId }, h)

/* ---- 调试 ---- */

export interface DebugHit {
  text: string
  source: string
  score: number | null
  rerank_score: number | null
  merged: boolean
  merged_child_count: number
  text_length: number
}

export interface DebugResponse {
  question: string
  hits: DebugHit[]
  trace?: RetrievalTrace | null
}

/**
 * 检索调试。`flags` 传检索增强——和 `/ask` 那套**同一套语义**（互斥，
 * 判定顺序 hyde → stepback → transform），后端也是同一个 `retrieve()` 在跑，
 * 所以这一页量到的片段差异就是策略本身的差异，不掺生成层。
 *
 * 三个字段都是可选的，且**只把打开的拼进 query**：全关时不带任何多余参数，
 * 请求和加这个功能之前逐字节一致。
 */
export const ragDebug = (
  question: string,
  rerank = true,
  top_k = 5,
  flags: Pick<AskOptions, 'use_transform' | 'use_hyde' | 'use_stepback'> = {},
) => {
  const params = new URLSearchParams({
    question,
    rerank: String(rerank),
    top_k: String(top_k),
  })
  for (const [k, v] of Object.entries(flags)) if (v) params.set(k, 'true')
  return get<DebugResponse>(`/api/rag/debug?${params}`)
}

/* ---- 文档 ---- */

export interface DocumentInfo {
  id: number
  filename: string
  chunk_count: number
  created_at: string
}

export interface DocumentListResponse {
  documents: DocumentInfo[]
  total: number
}

export interface CountResponse {
  chunk_count: number
}

export interface IndexJobInfo {
  id: number
  filename: string
  status: 'pending' | 'running' | 'done' | 'failed'
  chunk_count: number
  error: string
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface IndexJobListResponse {
  jobs: IndexJobInfo[]
  total: number
}

export interface UploadResponse {
  filename: string
  chunk_count: number
  duplicated: boolean
  job_id: number | null
  status: string
}

export const ragCount = () => get<CountResponse>('/api/rag/count')
export const ragDocuments = () => get<DocumentListResponse>('/api/rag/documents')
export const ragDeleteDocument = (id: number) => delJson(`/api/rag/documents/${id}`)
export const ragClear = () => delJson('/api/rag/clear')
export const ragUploadJobs = (ids?: number[]) => {
  const params = new URLSearchParams()
  for (const id of ids ?? []) params.append('ids', String(id))
  return get<IndexJobListResponse>('/api/rag/upload/jobs' + (params.size ? '?' + params.toString() : ''))
}
export const ragUploadJob = (id: number) => get<IndexJobInfo>(`/api/rag/upload/jobs/${id}`)

export const ragUpload = async (file: File): Promise<UploadResponse> => {
  const fd = new FormData()
  fd.append('file', file)
  const resp = await fetch('/api/rag/upload', { method: 'POST', body: fd })
  if (!resp.ok) throw new Error(await readError(resp))
  return resp.json()
}

/** 用一个批次查询等待所有上传任务，支持离开页面时取消。 */
export async function waitUploadJobs(
  ids: number[], onTick?: (jobs: IndexJobInfo[]) => void,
  { intervalMs = 1200, timeoutMs = 10 * 60 * 1000, signal }: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<IndexJobInfo[]> {
  const uniqueIds = [...new Set(ids)]
  const deadline = Date.now() + timeoutMs
  while (!signal?.aborted) {
    const batches = []
    for (let i = 0; i < uniqueIds.length; i += 200) batches.push(uniqueIds.slice(i, i + 200))
    const responses = await Promise.all(batches.map(batch => ragUploadJobs(batch)))
    if (signal?.aborted) break
    const jobs = responses.flatMap(response => response.jobs)
    onTick?.(jobs)
    if (jobs.length === uniqueIds.length && jobs.every(job => job.status === 'done' || job.status === 'failed')) return jobs
    if (Date.now() >= deadline) throw new Error('等待超时，任务仍在后台处理，可稍后查看进度')
    await new Promise<void>(resolve => {
      const finish = () => {
        clearTimeout(timer)
        signal?.removeEventListener('abort', finish)
        resolve()
      }
      const timer = setTimeout(finish, intervalMs)
      signal?.addEventListener('abort', finish, { once: true })
    })
  }
  throw new DOMException('已停止等待', 'AbortError')
}

/*
  这里原先有 `BAND_PASS = 0.8` / `BAND_EDGE = 0.5` / `band()`——把重排分分成
  「高 / 中 / 低」三档上色，界面上还写着「相关度高 / 中等 / 偏低」。

  **2026-09-19 实测后删掉了**：拿 60 问评测集量了一遍重排分分布，
  相关片段 251 条 vs 无关片段 349 条，两组**高度重叠**：

      相关：p25 0.606 | 中位 0.754 | p75 0.849
      无关：p25 0.403 | 中位 0.558 | p75 0.751

  任何阈值都两边不讨好——卡在 0.30（相关只误杀 4%），无关片段 89.7% 全放过；
  卡在 0.80（无关只剩 18%），57.4% 的相关片段被误杀。

  也就是说：**在这个语料上，重排分不能当二元判据用**。分档上色等于拿一个
  测不准的尺子判"好/坏"，而用户会当真——比不显示更糟。

  重排本身的**排序**是有用的（hybrid 的 MRR 0.735 > 纯向量 0.639），所以分数照显示、
  列表照按它排序，只是不再下结论。要恢复分档，先按当时的模型重新量一遍分布，
  并且只有当两组能分开时才加回来。

  `null` 不归任何档这条规则不受影响，仍然成立：**未知 ≠ 0**。
*/
