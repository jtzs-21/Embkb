<script setup lang="ts">
/**
 * 历史记录：后端记着的那些会话，在这里列出来，点一条就能接着聊。
 *
 * **为什么需要这个页面**：后端一直有持久化会话记忆（Redis，7 天），
 * 但前端从来不读它——消息只活在 Pinia 里，刷新就空。那份记忆等于对用户不存在。
 */
import { computed, onMounted, ref } from 'vue'
import ViewHeader from '@/components/ViewHeader.vue'
import { useChatStore } from '@/stores/chat'
import { clearMemory, listSessions, type SessionInfo } from '@/utils/kb'

const chatStore = useChatStore()

const sessions = ref<SessionInfo[]>([])
const backend = ref('')
const loading = ref(true)
const busyId = ref('')
const notice = ref<{ kind: 'ok' | 'warn' | 'err'; text: string } | null>(null)

const durable = computed(() => backend.value === 'redis')

const KIND: Record<string, { label: string; icon: string }> = {
  kb: { label: '知识库问答', icon: 'fa-solid fa-book-open' },
  chat: { label: '对话', icon: 'fa-regular fa-message' },
  agent: { label: 'Agent', icon: 'fa-solid fa-diagram-project' },
}

const kindOf = (k: string) => KIND[k] ?? { label: k, icon: 'fa-regular fa-comment' }
/** 认得出属于哪条路才恢复得了；认不出就只给删除 */
const canResume = (k: string) => k in KIND

async function refresh() {
  loading.value = true
  try {
    const r = await listSessions()
    sessions.value = r.sessions
    backend.value = r.backend
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  } finally {
    loading.value = false
  }
}

/**
 * 点开一条：把它所属的那条路切出来，并**把会话 id 接回去**。
 *
 * 接回去这一步是关键——不接的话屏幕上恢复了旧对话，下一条提问却发往一个
 * 全新会话，看着像"接着聊"，其实是各说各的。顺序在 `resumeSession` 里。
 */
async function resume(s: SessionInfo) {
  busyId.value = s.session_id
  notice.value = null
  try {
    await chatStore.resumeSession(s.session_id)
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  } finally {
    busyId.value = ''
  }
}

async function remove(s: SessionInfo) {
  busyId.value = s.session_id
  notice.value = null
  try {
    await clearMemory(s.session_id)
    notice.value = { kind: 'ok', text: `已删除「${s.title}」` }
    await refresh()
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  } finally {
    busyId.value = ''
  }
}

/**
 * 时间戳 → 人话。
 *
 * `updated_at` 可能是 null（后端反推不出时间时不编一个），那时**什么都不显示**——
 * 显示成 1970 年比不显示糟得多。
 */
function when(sec: number | null): string {
  if (sec === null) return ''
  const d = new Date(sec * 1000)
  if (Number.isNaN(d.getTime())) return ''
  const now = new Date()
  const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  if (d.toDateString() === now.toDateString()) return `今天 ${hhmm}`
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (d.toDateString() === yesterday.toDateString()) return `昨天 ${hhmm}`
  const md = `${d.getMonth() + 1} 月 ${d.getDate()} 日`
  return d.getFullYear() === now.getFullYear() ? md : `${d.getFullYear()} 年 ${md}`
}

onMounted(refresh)
</script>

<template>
  <div class="view">
    <ViewHeader title="历史记录" hint="服务重启也不会丢，点开可以接着聊">
      <template #actions>
        <button class="btn-ghost" type="button" :disabled="loading" @click="refresh">
          <i class="fa-solid fa-rotate-right" aria-hidden="true" /><span>刷新</span>
        </button>
      </template>
    </ViewHeader>

    <div class="stream">
      <p class="note" :class="durable ? 'ok' : 'warn'">
        <i
          :class="durable ? 'fa-solid fa-circle-info' : 'fa-solid fa-triangle-exclamation'"
          aria-hidden="true"
        />
        <span v-if="durable">
          新的知识库问答可回看引用和检索过程。旧记录、对话和 Agent 会话可回看问答正文。
        </span>
        <span v-else>
          当前没有连上 Redis，历史只存在本进程里 —— <strong>服务一重启，这张表就空了</strong>。
          想让它留下，去把 Redis 起起来。
        </span>
      </p>

      <p v-if="notice" class="notice" :class="notice.kind">
        <i
          :class="notice.kind === 'err' ? 'fa-solid fa-circle-exclamation' : 'fa-solid fa-circle-info'"
          aria-hidden="true"
        />
        <span>{{ notice.text }}</span>
      </p>

      <p v-if="loading" class="empty">正在加载…</p>
      <p v-else-if="!sessions.length" class="empty">
        还没有历史。去「知识库问答」「对话」或「Agent」里问一句，这里就会出现。
      </p>

      <ul v-else class="list">
        <li v-for="s in sessions" :key="s.session_id" class="row">
          <i :class="[kindOf(s.kind).icon, 'ico']" aria-hidden="true" />

          <button
            class="open"
            type="button"
            :disabled="!canResume(s.kind) || busyId === s.session_id"
            @click="resume(s)"
          >
            <span class="title" :title="s.title">
              {{ s.title }}
              <!-- 恢复出来的是**另一条**会话，屏幕上现在这段会被换掉。
                   不说一句的话，用户会以为点了没反应（内容看着差不多）。 -->
              <em v-if="busyId === s.session_id">正在打开…</em>
            </span>
            <span class="sub">
              <span class="chip chip-info">{{ kindOf(s.kind).label }}</span>
              <span class="num">{{ s.message_count }} 条消息</span>
              <span v-if="when(s.updated_at)" class="num">{{ when(s.updated_at) }}</span>
            </span>
          </button>

          <button class="icon-btn is-danger" type="button" title="删除" @click="remove(s)">
            <i class="fa-solid fa-trash" aria-hidden="true" />
            <span class="visually-hidden">删除</span>
          </button>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.view { display: flex; flex-direction: column; height: 100%; min-width: 0; }
.stream {
  flex: 1;
  overflow-y: auto;
  max-width: 940px;
  padding: 0 var(--sp-6) var(--sp-8);
}

.note {
  display: flex;
  align-items: flex-start;
  gap: var(--sp-2);
  margin: 0 0 var(--sp-4);
  padding: var(--sp-3);
  border-radius: var(--radius-md);
  font-size: var(--font-small);
  line-height: 1.7;
}
.note.ok { color: var(--text-soft); background: var(--surface-soft); }
.note.warn { color: var(--warning); background: var(--warning-soft); }
.note strong { font-weight: 600; }
.note code {
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--surface);
  font-size: 0.92em;
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: var(--sp-2);
  margin: 0 0 var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  font-size: var(--font-small);
  line-height: 1.6;
}
.notice.ok { color: var(--success); background: var(--surface-soft); }
.notice.err { color: var(--danger); background: var(--danger-soft); }

.empty { margin: var(--sp-4) 0 0; color: var(--muted); font-size: var(--font-small); }

.list { display: flex; flex-direction: column; gap: 2px; }
.row {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  transition: background var(--t-tap) var(--ease);
}
.row:hover { background: var(--surface-soft); }
.ico { flex: none; width: 16px; color: var(--muted); font-size: 13px; text-align: center; }

/* 恢复按钮和删除按钮互为兄弟节点。 */
.open {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.open:disabled { cursor: default; }
.title {
  display: block;
  overflow: hidden;
  color: var(--text-soft);
  font-size: var(--font-small);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.title em { margin-left: var(--sp-2); color: var(--muted); font-size: var(--font-small); font-style: normal; font-weight: 400; }
.sub { display: flex; align-items: center; gap: var(--sp-3); color: var(--muted); font-size: var(--font-small); }
.sub .num { font-variant-numeric: tabular-nums; }

@media (max-width: 720px) {
  .stream { padding: 0 var(--sp-4) var(--sp-6); }
}
</style>
