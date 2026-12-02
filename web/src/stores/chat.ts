import { defineStore } from 'pinia'
import { reactive } from 'vue'
import type { Message, RagStep, RetrievedChunk } from '@/types/chat'
import {
  agentChat,
  chatDify,
  chatStream,
  clearMemory,
  getSession,
  getSessionId,
  peekSessionId,
  ragAskStream,
  resetSessionId,
  setSessionId,
  type Citation,
  type KbScope,
  type SessionMessage,
} from '@/utils/kb'

export type NavKey = 'kb' | 'chat' | 'agent' | 'history' | 'debug' | 'documents'

/**
 * 真正带会话的三条路。其余三个（历史记录 / 检索调试 / 文档库）背后没有会话，
 * 用它们去算 session id 会凭空造出一个谁也不会读的键。
 */
export const CHAT_NAVS: NavKey[] = ['kb', 'chat', 'agent']

export type AgentBackend = 'local' | 'dify'

export type KbMode = 'hybrid' | 'transform' | 'hyde' | 'stepback'

/** 检索策略 → 请求体里那三个布尔字段。**最多只会有一个是 true。** */
export function kbModeFlags(mode: KbMode) {
  return {
    use_transform: mode === 'transform',
    use_hyde: mode === 'hyde',
    use_stepback: mode === 'stepback',
  }
}

export const KB_MODES: { key: KbMode; label: string; hint: string }[] = [
  /*
    提示里**只报差距档位，不报小数点后三位**：实测同一份代码重跑，数字就会动
    ±0.02~0.05（检索本身不是逐位可复现的：Milvus 近似 ANN + 远端重排都会抖）。
    报一个精确到千分位的数，等于把一个测不准的量说成测准了。

    要具体数字看 README 的管线对比表，那里同时写着两个噪声源。
  */
  {
    key: 'hybrid',
    label: '混合检索',
    hint: 'BM25 + 向量 + RRF + 重排。默认——六个指标上都没有哪条增强能稳定超过它',
  },
  {
    key: 'transform',
    label: '问题改写',
    hint: '把口语问题改写成术语密集的检索式（往具体走）。实测 hit@5 比默认低约 0.07，三个增强里最差的一个',
  },
  {
    key: 'hyde',
    label: '假设文档',
    hint: 'HyDE：让模型先编一段"假设的文档答案"，用它的向量去搜（换成文档的语言）。实测 hit@3、MRR 略高于默认，hit@5 略低——差异都在噪声内',
  },
  {
    key: 'stepback',
    label: 'Step-back',
    hint: '先抽象出上位问题，与原问题拼接后检索（往抽象走）。实测 hit@3、MRR 略高于默认，hit@5 略低——差异都在噪声内',
  },
]

/** 后端的 `retrieval_mode`（`hybrid` / `hybrid_transform` / …）→ 界面上那个中文名。 */
export function retrievalModeLabel(raw: string | null | undefined): string | null {
  if (!raw) return null
  if (raw === 'can_manual') return 'CAN 手册资料包'
  const key = (raw === 'hybrid' ? 'hybrid' : raw.replace(/^hybrid_/, '')) as KbMode
  return KB_MODES.find(m => m.key === key)?.label ?? raw
}

const STEP_ICON: Record<string, string> = {
  ask: '💬',
  recall: '🔍',
  merge: '🧩',
  rerank: '✅',
  generate: '✍️',
  answer: '🎯',
}

/** 三条路各自的界面文案。措辞对着各自后端写，不是编的： */
type ModeCopy = {
  label: string
  idleStatus: string
  placeholder: string
  footerHint: string
  panelEmptyTitle: string
  panelEmptyLead: string
  hasEvidence: boolean
}

const MODE_COPY: Record<NavKey, ModeCopy> = {
  kb: {
    label: '知识库问答 · 带引用',
    idleStatus: '知识库在线',
    placeholder: '和知识库说点什么吧…（Shift+Enter 换行）',
    footerHint: '回答会标注来源，可以点开核对',
    panelEmptyTitle: '等待一次提问',
    panelEmptyLead: '检索步骤、最高重排分和引用来源会实时出现在这里。',
    hasEvidence: true,
  },
  chat: {
    label: '对话 · 不检索',
    idleStatus: '模型在线',
    placeholder: '直接聊，不走检索…（Shift+Enter 换行）',
    footerHint: '这条路不查知识库，回答里没有引用',
    panelEmptyTitle: '这条路不做检索',
    panelEmptyLead: '模型凭自己知道的答，所以这里不会有检索步骤和引用来源。想要带引用的答案，走「知识库问答」。',
    hasEvidence: false,
  },
  agent: {
    label: 'Agent · 可联网',
    idleStatus: 'Agent 就绪',
    placeholder: '给 Agent 一个任务，它会自己决定要不要联网…（Shift+Enter 换行）',
    footerHint: 'Agent 自己去查，检索步骤和引用会回填到这里',
    panelEmptyTitle: '等待一次提问',
    panelEmptyLead: 'Agent 决定调用工具后，检索步骤和引用来源会实时出现在这里。',
    hasEvidence: true,
  },
  // 非对话页面共用知识库工作台的默认文案。
  history: {
    label: '历史记录',
    idleStatus: '历史记录',
    placeholder: '和知识库说点什么吧…（Shift+Enter 换行）',
    footerHint: '回答会标注来源，可以点开核对',
    panelEmptyTitle: '等待一次提问',
    panelEmptyLead: '检索步骤、最高重排分和引用来源会实时出现在这里。',
    hasEvidence: true,
  },
  debug: {
    label: '检索调试',
    idleStatus: '知识库在线',
    placeholder: '和知识库说点什么吧…（Shift+Enter 换行）',
    footerHint: '回答会标注来源，可以点开核对',
    panelEmptyTitle: '等待一次提问',
    panelEmptyLead: '检索步骤、最高重排分和引用来源会实时出现在这里。',
    hasEvidence: true,
  },
  documents: {
    label: '文档库',
    idleStatus: '知识库在线',
    placeholder: '和知识库说点什么吧…（Shift+Enter 换行）',
    footerHint: '回答会标注来源，可以点开核对',
    panelEmptyTitle: '等待一次提问',
    panelEmptyLead: '检索步骤、最高重排分和引用来源会实时出现在这里。',
    hasEvidence: true,
  },
}

/** 把后端 Citation 转成组件读的 RetrievedChunk。字段名沿用 SuperMew 的。 */
function toChunk(c: Citation): RetrievedChunk {
  return {
    citation_id: c.citation_id,
    filename: c.source,
    page_start: c.page_start,
    page_end: c.page_end,
    source_url: c.source_url,
    source_revision: c.source_revision,
    source_section: c.source_section,
    snippet: c.snippet,
    text: c.text || c.snippet,
    rerank_score: c.score,
    merged: c.merged,
    merged_child_count: c.merged_child_count,
    text_length: c.text_length,
  }
}

let localId = 1

const KB_SCOPE_STORAGE = 'embkb.kb.scope'

function historyMessage(message: SessionMessage): Message {
  const restored = { id: localId++, isUser: message.role === 'user', text: message.text }
  if (!message.replay) return restored
  const { citations, steps, trace, verdict } = message.replay
  return {
    ...restored,
    verdict,
    ragSteps: steps,
    ragTrace: { ...trace, retrieved_chunks: citations.map(toChunk) },
  }
}

export const useChatStore = defineStore('chat', {
  state: () => ({
    messages: [] as Message[],
    _histories: {} as Partial<Record<NavKey, Message[]>>,
    /**
     * 这一格有没有从后端拉过历史。见 `loadThread`——切导航时会再调一次它，
     * 没有这道闸的话每点一次侧栏就多一个请求。
     */
    _loaded: {} as Partial<Record<NavKey, boolean>>,
    userInput: '',
    activeNav: 'kb' as NavKey,
    /** Agent 视图走哪个后端： */
    agentBackend: 'local' as AgentBackend,
    /** 知识库问答用哪条检索策略。**不持久化**：刷新后回到 `hybrid`。 */
    kbMode: 'hybrid' as KbMode,
    kbAllowWeb: true,
    kbScope: (localStorage.getItem(KB_SCOPE_STORAGE) === 'stm32f103c8t6-can' ? 'stm32f103c8t6-can' : 'general') as KbScope,
    threadId: getSessionId('kb'),
    loadingThreadId: '',
    threadLoadError: '',
    busy: false,
    /**
     * 这一轮正在生成的那条消息。步骤往它身上写。
     *
     * 不能另存一个"最近步骤"数组：组件读的是**消息自己的** ragSteps，
     * 存成两份就会出现「步骤收到了但界面上一片空白」。
     */
    _currentBot: null as Message | null,
    requestedAt: Date.now(),
    /** 当前流式请求的中止函数。「停止」按钮靠它真的掐断连接 */
    _abort: null as (() => void) | null,
  }),

  getters: {
    isLoading(state): boolean {
      return state.busy
    },

    currentRunStatus(state): string | null {
      return state.busy ? 'running' : null
    },

    isViewingStreamingThread(state): boolean {
      return state.busy
    },

    isInputLocked(state): boolean {
      return state.busy
    },

    modeCopy(state): ModeCopy {
      if (state.activeNav === 'agent' && state.agentBackend === 'dify') {
        return {
          label: 'Agent · Dify 多智能体',
          idleStatus: 'Dify 模式',
          placeholder: '交给 Dify 的多智能体（主管 + 专家）…（Shift+Enter 换行）',
          footerHint: '由 Dify 平台编排，步骤会回传，但拿不到引用明细',
          panelEmptyTitle: '等待一次提问',
          panelEmptyLead: 'Dify 决定调用子专家后，检索步骤会实时出现在这里；引用明细它不返回。',
          hasEvidence: true,
        }
      }
      return MODE_COPY[state.activeNav] ?? MODE_COPY.kb
    },
  },

  actions: {
    /**
     * 发一问。三条路都走 SSE 流式。
     *
     * 区别在推什么：知识库那条会先推检索阶段事件（召回/合并/重排），
     * 另外两条没有检索这一说，只有 token。
     */
    async handleSend() {
      const q = this.userInput.trim()
      if (!q || this.busy) return

      this.userInput = ''
      this.messages.push({ id: localId++, isUser: true, text: q })

      // 后续 token 更新必须经过响应式代理。
      const bot = reactive<Message>({
        id: localId++,
        isUser: false,
        text: '',
        isThinking: true,
        thinkingStartedAt: Date.now(),
        ragSteps: [],
      })
      this.messages.push(bot)
      this._currentBot = bot

      this.busy = true
      this.requestedAt = Date.now()
      this.resetSteps()
      this.setStep('ask')

      try {
        if (this.activeNav === 'kb') {
          await this.askKnowledge(bot, q)
        } else {
          await this.askStreaming(bot, q)
        }
      } catch (e) {
        const idx = this.messages.indexOf(bot)
        if (idx >= 0) this.messages.splice(idx, 1)
        this._currentBot = null
        this.messages.push({
          id: localId++,
          isUser: false,
          text: e instanceof Error ? e.message : String(e),
          isError: true,
        })
      } finally {
        this.busy = false
      }
    },

    async askKnowledge(bot: Message, q: string) {
      let settled = false

      await new Promise<void>(resolve => {
        const settle = () => {
          if (settled) return
          settled = true
          resolve()
        }

        this._abort = ragAskStream(q, {
          // 保持思考轨迹，直到第一批正文到达。
          onStep: (step, detail) => {
            // 兼容旧版后端发出的字符串步骤。
            if (typeof step === 'string') this.setStep(step, detail || undefined)
            else this.pushStep(step)
          },
          onToken: t => {
            bot.isThinking = false
            bot.text += t
          },
          onResult: r => {
            bot.text = r.answer
            bot.isThinking = false
            bot.verdict = r.verdict ?? 'answer'
            bot.ragTrace = {
              ...(r.trace ?? {}),
              retrieved_chunks: (r.citations ?? []).map(toChunk),
            }
          },
          onError: e => {
            const idx = this.messages.indexOf(bot)
            if (idx >= 0) this.messages.splice(idx, 1)
            this._currentBot = null
            this.messages.push({ id: localId++, isUser: false, text: e, isError: true })
            settle()
          },
          onDone: settle,
        },
        {
          session_id: getSessionId(this.sessionKey()),
          ...(this.kbScope === 'general'
            ? { ...kbModeFlags(this.kbMode), allow_web: this.kbAllowWeb }
            : { scope: this.kbScope, allow_web: false }),
        })
      })
      this._abort = null

      // 移除中途取消或断流留下的空消息。拒答仍需发送正文帧。
      if (!bot.text) {
        const idx = this.messages.indexOf(bot)
        if (idx >= 0) this.messages.splice(idx, 1)
        // 出错时上面已经把 _currentBot 置空了，这里别把刚推的那条错误消息顶掉
        if (this._currentBot === bot) this._currentBot = null
        return
      }
      this.finishSteps(bot.verdict)
    },

    async askStreaming(bot: Message, q: string) {
      const session = getSessionId(this.sessionKey())
      const fn =
        this.activeNav === 'agent'
          ? this.agentBackend === 'dify'
            ? chatDify
            : agentChat
          : chatStream

      await new Promise<void>(resolve => {
        this._abort = fn(q, session, {
          // 两种帧形状都收，理由同 askKnowledge：
          // 后端已升级成对象帧，字符串那条是给"前端比后端旧"留的退路。
          onStep: (step, detail) => {
            if (typeof step === 'string') this.setStep(step, detail || undefined)
            else this.pushStep(step)
          },
          onResult: r => {
            bot.text = r.answer
            bot.isThinking = false
            if (!r.citations?.length) return
            bot.ragTrace = {
              ...(r.trace ?? {}),
              retrieved_chunks: r.citations.map(toChunk),
            }
          },
          onToken: t => {
            if (bot.isThinking) {
              bot.isThinking = false
              // 已收到服务端步骤时，保留其时间线顺序。
              if (!(bot.ragSteps ?? []).some(s => s.elapsed_ms != null)) {
                this.setStep('generate')
              }
            }
            bot.text += t
          },
          onError: e => {
            const idx = this.messages.indexOf(bot)
            if (idx >= 0) this.messages.splice(idx, 1)
            this._currentBot = null
            this.messages.push({ id: localId++, isUser: false, text: e, isError: true })
            resolve()
          },
          onDone: () => resolve(),
        })
      })
      this._abort = null

      if (!bot.text) {
        const idx = this.messages.indexOf(bot)
        if (idx >= 0) this.messages.splice(idx, 1)
      }
      this.finishSteps()
    },


    resetSteps() {
      if (this._currentBot) this._currentBot.ragSteps = []
    },

    /**
     * 记一步。直接写进当前这条消息的 ragSteps——那是组件真正读的地方。
     *
     * （原先写的是一个独立的 lastSteps 数组，但**没有任何组件读它**，
     *   于是步骤一直在被收集、界面永远只有「正在思考中」。少存一份就少一个坑。）
     */
    setStep(key: string, detail?: string) {
      const bot = this._currentBot
      if (!bot) return
      if (!bot.ragSteps) bot.ragSteps = []
      bot.ragSteps.push({
        label: STEP_LABEL[key] ?? key,
        icon: STEP_ICON[key],
        detail,
      })
    },

    pushStep(step: RagStep) {
      const bot = this._currentBot
      if (!bot) return
      if (!bot.ragSteps) bot.ragSteps = []
      bot.ragSteps.push(step)
    },

    finishSteps(verdict?: string) {
      if (verdict === 'no_knowledge' || verdict === 'clarify') return
      const steps = this._currentBot?.ragSteps ?? []
      if (steps.some(s => s.elapsed_ms != null)) return
      this.setStep('answer')
    },


    switchMode(from: NavKey, to: NavKey) {
      this._histories[from] = this.messages
      this.messages = this._histories[to] ?? []
      // 三种对话各自使用独立会话 ID。
      if (CHAT_NAVS.includes(to)) this.threadId = getSessionId(this.sessionKey(to))
    },

    /** 这条路在会话 id 里叫什么。**Agent 要带上后端**。 */
    sessionKey(nav?: NavKey): string {
      // 不写成默认参数 `nav = this.activeNav`：TypeScript 在默认参数里
      // 推不出 `this` 的类型（TS2683）。
      const n = nav ?? this.activeNav
      return n === 'agent' ? `agent-${this.agentBackend}` : n
    },

    /** 换 Agent 后端。id 得跟着换，否则切回去时人还在同一个会话上 */
    pickAgentBackend(key: AgentBackend) {
      this.agentBackend = key
      this.threadId = getSessionId(this.sessionKey())
    },

    /** 换知识库问答的检索策略。**不动 threadId**——四种模式共用同一段会话 */
    pickKbMode(key: KbMode) {
      this.kbMode = key
    },

    pickKbScope(scope: KbScope) {
      if (scope === this.kbScope || this.busy) return
      this.kbScope = scope
      localStorage.setItem(KB_SCOPE_STORAGE, scope)
      this.handleNewChat()
    },

    restoreKbScope(messages: SessionMessage[]) {
      this.kbScope = messages.at(-1)?.replay?.trace.scope === 'stm32f103c8t6-can'
        ? 'stm32f103c8t6-can' : 'general'
      localStorage.setItem(KB_SCOPE_STORAGE, this.kbScope)
    },

    /** 换一条路径：清空消息、换一段会话 */
    handleNewChat() {
      this.messages = []
      this._currentBot = null
      this.threadId = resetSessionId(this.sessionKey())
    },

    /** 把某条路的后端历史拉回界面。 */
    async loadThread(target?: NavKey) {
      const nav = target ?? this.activeNav
      if (!CHAT_NAVS.includes(nav) || this._loaded[nav]) return
      // 仅恢复已存在的会话 ID，避免首次打开时发起无效请求。
      const sid = peekSessionId(this.sessionKey(nav))
      if (!sid) return
      this._loaded[nav] = true
      try {
        const detail = await getSession(sid)
        // 请求期间若用户已开始对话，保留当前消息。
        if (peekSessionId(this.sessionKey(nav)) !== sid ||
            (this.activeNav === nav && this.messages.length) || this._histories[nav]?.length) return
        if (nav === 'kb') this.restoreKbScope(detail.messages)
        const restored = detail.messages.map(historyMessage)
        this._histories[nav] = restored
        // 只有正停在这条路上才换屏幕上的那份；否则先备着，切过去时
        // `switchMode` 会把它换上。
        if (this.activeNav === nav) this.messages = restored
      } catch {
        // 404 = 这条会话还没说过话，或者已经过期。都是正常情况，不打扰用户。
      }
    },

    async resumeSession(sessionId: string): Promise<void> {
      const kind = sessionId.split('-')[0]
      const nav = (['kb', 'chat', 'agent'] as NavKey[]).find(k => k === kind)
      if (!nav) throw new Error(`不认识这条会话：${sessionId}`)

      const detail = await getSession(sessionId)

      // Agent 那栏有两条后端，id 的第二段写着用哪条（见 `sessionKey`）。
      // 老 id（`agent-<时间>-<随机>`）没有这一段，按本地 Agent 处理。
      //
      // 这里直接赋值、不走 `pickAgentBackend`：那个 action 会顺手重算
      // `threadId`，而此刻 `activeNav` 还是 `history`，算出来是个空号。
      // 后端切完就够了，id 由下面 `switchMode` 那一下落定。
      if (nav === 'agent') {
        this.agentBackend = sessionId.startsWith('agent-dify-') ? 'dify' : 'local'
      }
      if (nav === 'kb') this.restoreKbScope(detail.messages)
      setSessionId(this.sessionKey(nav), sessionId)
      this._loaded[nav] = true
      this._histories[nav] = detail.messages.map(historyMessage)
      this._currentBot = null
      if (this.activeNav === nav) {
        // 同页面恢复时，导航监听不会触发。
        this.messages = this._histories[nav] ?? []
        this.threadId = sessionId
      } else {
        this.activeNav = nav
      }
    },

    async handleClearChat() {
      try {
        await clearMemory(this.threadId)
      } catch {
        /* 会话本来就空时后端返回 404，不是错误 */
      }
      this.handleNewChat()
    },

    handleStop() {
      this._abort?.()
      this._abort = null
    },

    resetWorkspace() {
      this.messages = []
      this.userInput = ''
      this._currentBot = null
    },


  },
})

const STEP_LABEL: Record<string, string> = {
  ask: '已提交问题',
  recall: '检索知识库',
  merge: '父块合并',
  rerank: '重排打分',
  generate: '正在生成回答…',
  answer: '回答完成',
}
