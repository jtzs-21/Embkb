<script setup lang="ts">
/**
 * 文档库：知识库的进料口。
 *
 * **上传是异步的**：接口只做「落盘 + 建任务」就返回（几百毫秒），
 * 解析和向量化由后台 worker 做——一份几百页的 PDF 要几分钟，
 * 同步等会把请求挂死。这里拿了 job_id 之后轮询它的状态。
 *
 * 文档多起来之后列表会长到要划很久，所以默认只铺一屏，底部按钮一批一批放出来。
 */
import { computed, onMounted, ref, onUnmounted } from 'vue'
import {
  ragClear, ragCount, ragDeleteDocument, ragDocuments, ragUpload,
  ragUploadJobs, waitUploadJobs,
} from '@/utils/kb'
import type { DocumentInfo, IndexJobInfo } from '@/utils/kb'
import ViewHeader from '@/components/ViewHeader.vue'
import DocumentImpact from './DocumentImpact.vue'
import { useLibraryStore } from '@/stores/library'

const PAGE = 10
const library = useLibraryStore()

const docs = ref<DocumentInfo[]>([])
const shown = ref(PAGE)
const chunks = ref<number | null>(null)
const loading = ref(true)
const busy = ref(false)
const dragging = ref(false)
const notice = ref<{ kind: 'ok' | 'warn' | 'err'; text: string } | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
/** 正在跑的任务。worker 是串行处理的，所以这里可能同时排着好几个。 */
const running = ref<IndexJobInfo[]>([])

const visible = computed(() => docs.value.slice(0, shown.value))
const remaining = computed(() => Math.max(0, docs.value.length - shown.value))

async function refresh() {
  loading.value = true
  try {
    const [list, count, jobs] = await Promise.all([ragDocuments(), ragCount(), ragUploadJobs()])
    docs.value = list.documents
    chunks.value = count.chunk_count
    library.update(list.total, count.chunk_count)
    running.value = jobs.jobs.filter(j => j.status === 'pending' || j.status === 'running')
    shown.value = PAGE // 重新载入回到第一页
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  } finally {
    loading.value = false
  }
}

const waiting = new AbortController()
let polling = false

async function upload(files: FileList | null) {
  if (!files?.length || busy.value) return
  busy.value = true
  notice.value = null
  let dup = 0, fail = 0
  const jobIds: number[] = []
  try {
    for (const file of Array.from(files)) {
      if (waiting.signal.aborted) return
      try {
        const response = await ragUpload(file)
        if (response.duplicated) dup++
        else if (response.job_id !== null) jobIds.push(response.job_id)
      } catch {
        fail++
      }
    }
    if (!jobIds.length) {
      notice.value = { kind: fail ? 'warn' : 'ok', text: [dup && `${dup} 份已存在，跳过`, fail && `${fail} 份提交失败`].filter(Boolean).join('，') || '没有可处理的文件' }
      return
    }
    notice.value = { kind: 'ok', text: `已提交 ${jobIds.length} 份，正在后台入库…` }
    await refresh()
    const settled = await waitUploadJobs(jobIds, jobs => {
      running.value = jobs.filter(job => job.status === 'pending' || job.status === 'running')
    }, { signal: waiting.signal })
    const failedJobs = settled.filter(job => job.status === 'failed')
    const okCount = settled.filter(job => job.status === 'done').length
    const parts = [
      okCount && `成功入库 ${okCount} 份`, dup && `${dup} 份已存在`,
      fail && `${fail} 份提交失败`, failedJobs.length && `${failedJobs.length} 份入库失败`,
    ].filter(Boolean)
    notice.value = { kind: failedJobs.length || fail ? 'warn' : 'ok', text: parts.join('，') }
    if (failedJobs.length) notice.value.text += `　例：${failedJobs[0].filename} — ${failedJobs[0].error || '未知原因'}`
  } catch (error) {
    if (!waiting.signal.aborted) notice.value = { kind: 'warn', text: error instanceof Error ? error.message : String(error) }
  } finally {
    busy.value = false
    if (!waiting.signal.aborted) await refresh()
  }
}

/** 空闲时只保留一个在途的任务列表轮询。 */
async function refreshRunningOnly() {
  if (polling || busy.value || waiting.signal.aborted) return
  polling = true
  try {
    const jobs = await ragUploadJobs()
    running.value = jobs.jobs.filter(job => job.status === 'pending' || job.status === 'running')
    if (!running.value.length) await refresh()
  } catch {
    // 下一轮重试。
  } finally {
    polling = false
  }
}

function onDrop(e: DragEvent) {
  dragging.value = false
  upload(e.dataTransfer?.files ?? null)
}

async function remove(doc: DocumentInfo) {
  try {
    await ragDeleteDocument(doc.id)
    notice.value = { kind: 'ok', text: `已删除《${doc.filename}》` }
    await refresh()
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  }
}

async function clearAll() {
  try {
    await ragClear()
    notice.value = { kind: 'ok', text: '向量库与文档记录已清空' }
    await refresh()
  } catch (e) {
    notice.value = { kind: 'err', text: e instanceof Error ? e.message : String(e) }
  }
}

let timer: number | undefined
onMounted(() => {
  refresh()
  timer = window.setInterval(() => { if (running.value.length) void refreshRunningOnly() }, 3000)
})
onUnmounted(() => { waiting.abort(); if (timer) window.clearInterval(timer) })
</script>

<template>
  <div class="view">
    <ViewHeader title="文档库" hint="上传文档、查已入库的文件">
      <template #actions>
        <DocumentImpact />
        <button class="btn-ghost" type="button" :disabled="loading" @click="refresh">
          <i class="fa-solid fa-rotate-right" aria-hidden="true" /><span>刷新</span>
        </button>
        <button class="btn-danger" type="button" :disabled="!docs.length" @click="clearAll">
          <i class="fa-solid fa-trash" aria-hidden="true" /><span>清空全部</span>
        </button>
      </template>
    </ViewHeader>

    <div class="stream">
      <div
        class="drop" :class="{ over: dragging, busy }"
        role="button" tabindex="0"
        @click="fileInput?.click()"
        @keydown.enter.prevent="fileInput?.click()"
        @keydown.space.prevent="fileInput?.click()"
        @dragover.prevent="dragging = true"
        @dragleave="dragging = false"
        @drop.prevent="onDrop"
      >
        <i class="fa-solid fa-cloud-arrow-up drop-ic" aria-hidden="true" />
        <p>
          <strong>{{ busy ? '正在提交…' : '把文件拖到这里，或点击选择' }}</strong>
          <span>PDF / Word / Excel / PPT / TXT / Markdown / HTML / CSV，扫描件自动走多模态识别</span>
        </p>
        <input
          ref="fileInput" type="file" multiple class="visually-hidden"
          accept=".pdf,.txt,.md,.log,.csv,.html,.htm,.docx,.xlsx,.pptx"
          @change="upload(($event.target as HTMLInputElement).files)"
        />
      </div>

      <p v-if="notice" class="notice" :class="notice.kind">
        <i
          :class="notice.kind === 'err' ? 'fa-solid fa-circle-exclamation' : 'fa-solid fa-circle-info'"
          aria-hidden="true"
        />
        <span>{{ notice.text }}</span>
      </p>

      <section v-if="running.length" class="jobs">
        <h2><i class="fa-solid fa-spinner fa-spin" aria-hidden="true" />后台入库中 · {{ running.length }} 份</h2>
        <ul>
          <li v-for="j in running" :key="j.id">
            <i class="fa-regular fa-file-lines" aria-hidden="true" />
            <span class="jname" :title="j.filename">{{ j.filename }}</span>
            <span class="chip chip-edge">{{ j.status === 'running' ? '处理中' : '排队中' }}</span>
          </li>
        </ul>
      </section>

      <div class="stats">
        <span><b class="num">{{ docs.length }}</b> 份文档</span>
        <span><b class="num">{{ chunks === null ? '—' : chunks.toLocaleString('zh-CN') }}</b> 个片段</span>
      </div>

      <p v-if="loading" class="empty">正在加载…</p>
      <p v-else-if="!docs.length" class="empty">还没有文档。上传之后就能在「知识库问答」里提问了。</p>

      <ul v-else class="list">
        <li v-for="d in visible" :key="d.id" class="doc">
          <i class="fa-regular fa-file-lines ico" aria-hidden="true" />
          <span class="name" :title="d.filename">{{ d.filename }}</span>
          <span class="meta num">{{ d.chunk_count }} 片段</span>
          <button class="icon-btn is-danger del" type="button" title="删除" @click="remove(d)">
            <i class="fa-solid fa-trash" aria-hidden="true" />
            <span class="visually-hidden">删除</span>
          </button>
        </li>
      </ul>

      <button v-if="remaining" class="btn-ghost more" type="button" @click="shown += PAGE">
        加载更多（还有 {{ remaining }} 份）
      </button>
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

.drop {
  display: flex;
  align-items: center;
  gap: var(--sp-4);
  padding: var(--sp-6);
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius-lg);
  color: var(--muted);
  cursor: pointer;
  transition: border-color var(--t-tap) var(--ease), background var(--t-tap) var(--ease),
              color var(--t-tap) var(--ease), transform var(--t-tap) var(--ease);
}
.drop:hover, .drop.over {
  border-color: var(--accent);
  color: var(--text-soft);
  background: var(--surface-soft);
  transform: translateY(-1px);
}
.drop.busy { opacity: 0.6; cursor: progress; }
.drop-ic { flex: none; font-size: 22px; color: var(--accent); }
.drop p { display: flex; flex-direction: column; gap: 3px; margin: 0; }
.drop strong { color: var(--text-soft); font-size: var(--font-ui); font-weight: 600; }
.drop span { font-size: var(--font-small); }

.notice {
  display: flex;
  align-items: flex-start;
  gap: var(--sp-2);
  margin: var(--sp-3) 0 0;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  font-size: var(--font-small);
  line-height: 1.6;
}
.notice.ok { color: var(--success); background: var(--surface-soft); }
.notice.warn { color: var(--warning); background: var(--warning-soft); }
.notice.err { color: var(--danger); background: var(--danger-soft); }

/* ---- 后台任务 ---- */
.jobs {
  margin-top: var(--sp-4);
  padding: var(--sp-3);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
}
.jobs h2 {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 var(--sp-2);
  color: var(--warning);
  font-size: var(--font-micro);
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}
.jobs ul { display: flex; flex-direction: column; gap: 4px; }
.jobs li { display: flex; align-items: center; gap: var(--sp-2); font-size: var(--font-small); }
.jobs li > i { color: var(--muted); font-size: 11px; }
.jname { flex: 1; min-width: 0; overflow: hidden; color: var(--text-soft); text-overflow: ellipsis; white-space: nowrap; }

.stats {
  display: flex;
  gap: var(--sp-6);
  margin: var(--sp-5) 0 var(--sp-3);
  padding-bottom: var(--sp-3);
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: var(--font-small);
}
.stats b { color: var(--text); font-weight: 700; }

.empty { margin: var(--sp-4) 0 0; color: var(--muted); font-size: var(--font-small); }

.list { display: flex; flex-direction: column; }
.doc {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  transition: background var(--t-tap) var(--ease);
}
.doc:hover { background: var(--surface-soft); }
.ico { flex: none; color: var(--muted); font-size: 13px; }
.name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--text-soft);
  font-size: var(--font-small);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.meta { flex: none; color: var(--muted); font-size: var(--font-small); }
.del { width: 28px; height: 28px; }

.more { width: 100%; height: 34px; margin-top: var(--sp-4); justify-content: center; }

.btn-danger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: auto;
  height: auto;
  min-height: 34px;
  padding: 0 var(--sp-4);
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-md);
  color: var(--text-soft);
  background: var(--surface);
  font-size: var(--font-small);
  font-weight: 600;
  white-space: nowrap;
}
.btn-danger:hover:not(:disabled) {
  color: var(--danger);
  border-color: color-mix(in srgb, var(--danger) 35%, transparent);
  background: var(--danger-soft);
}
.btn-danger:disabled { opacity: 0.45; cursor: not-allowed; }

@media (max-width: 720px) {
  .stream { padding: 0 var(--sp-4) var(--sp-6); }
  .drop { padding: var(--sp-4); }
}
</style>
