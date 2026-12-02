<script setup lang="ts">
import { computed, ref } from 'vue'
import { useChatStore } from '@/stores/chat'
import { compareImpact, getImpactIndexes, rerunImpactCase, type ImpactReport, type ImpactRerun } from '@/utils/kb'

const chat = useChatStore()
const dialog = ref<HTMLDialogElement>()
const baseline = ref<File>()
const candidate = ref<File>()
const source = ref('ST RM0008')
const revision = ref('RM0008 Rev 9')
const index = ref('')
const indexes = ref<Awaited<ReturnType<typeof getImpactIndexes>>>()
const report = ref<ImpactReport>()
const results = ref<Record<string, ImpactRerun | string>>({})
const busy = ref(false)
const running = ref('')
const error = ref('')
const limit = ref(30)
const labels = { replace: '修改', insert: '新增', delete: '删除' }
const working = computed(() => busy.value || !!running.value)
const caseRows = computed(() => (report.value?.cases ?? []).map(item => {
  const result = results.value[item.id]
  return { ...item, result: typeof result === 'string' ? null : result, error: typeof result === 'string' ? result : '' }
}))

function clearReport() {
  report.value = undefined
  results.value = {}
  error.value = ''
  limit.value = 30
}

function pick(key: 'baseline' | 'candidate', event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (key === 'baseline') baseline.value = file
  else candidate.value = file
  clearReport()
}

async function open() {
  dialog.value?.showModal()
  try { indexes.value = await getImpactIndexes() } catch { indexes.value = undefined }
}

async function compare() {
  if (working.value || !baseline.value || !candidate.value || !source.value.trim()) return
  clearReport()
  busy.value = true
  const form = new FormData()
  form.set('baseline', baseline.value)
  form.set('candidate', candidate.value)
  form.set('source', source.value.trim())
  form.set('baseline_revision', revision.value)
  form.set('baseline_index', index.value)
  try { report.value = await compareImpact(form) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

async function rerun(id: string) {
  if (working.value || !report.value || !candidate.value) return
  const form = new FormData()
  form.set('candidate', candidate.value)
  form.set('candidate_sha256', report.value.candidate.sha256)
  form.set('source', report.value.source)
  form.set('case_id', id)
  running.value = id
  try { results.value[id] = await rerunImpactCase(form) }
  catch (e) { results.value[id] = (e as Error).message }
  finally { running.value = '' }
}

async function openHistory(id: string) {
  try {
    await chat.resumeSession(id)
    dialog.value?.close()
  } catch (e) {
    error.value = (e as Error).message
  }
}
</script>

<template>
  <button class="impact-trigger btn-ghost" type="button" aria-haspopup="dialog" @click="open">
    <i class="fa-solid fa-code-compare" aria-hidden="true" /> 变更影响
  </button>
  <dialog ref="dialog" class="impact-dialog" aria-labelledby="impact-title">
    <header>
      <h2 id="impact-title">资料变更影响</h2>
      <button type="button" aria-label="关闭变更影响" title="关闭" @click="dialog?.close()"><i class="fa-solid fa-xmark" aria-hidden="true" /></button>
    </header>
    <details v-if="indexes" class="index-summary">
      <summary>当前索引 {{ indexes.active }}</summary>
      <p v-if="!indexes.versions.length" class="muted">暂无版本清单</p>
      <ul v-else><li v-for="item in indexes.versions" :key="item.generation">{{ item.generation }} · {{ item.status }}<span v-if="item.source_generation"> · 基准 {{ item.source_generation }}</span></li></ul>
    </details>
    <form @submit.prevent="compare">
      <div class="pair">
        <label>基准文件 <input aria-label="基准文件" type="file" accept=".pdf,.md,.txt" :disabled="working" required @change="pick('baseline', $event)" /></label>
        <label>候选文件 <input aria-label="候选文件" type="file" accept=".pdf,.md,.txt" :disabled="working" required @change="pick('candidate', $event)" /></label>
        <label>引用来源名 <input v-model="source" :disabled="working" required maxlength="260" @input="clearReport" /></label>
        <label>旧版文档版本 <input v-model="revision" :disabled="working" maxlength="80" placeholder="选填" @input="clearReport" /></label>
        <label>历史索引筛选
          <select v-model="index" :disabled="working" @change="clearReport">
            <option value="">全部已保留历史</option>
            <option v-for="name in [...new Set(indexes ? [indexes.active, ...indexes.versions.map(item => item.generation)] : [])]" :key="name">{{ name }}</option>
          </select>
        </label>
      </div>
      <button class="primary" type="submit" :disabled="working">{{ busy ? '比较中…' : '比较版本' }}</button>
    </form>
    <p v-if="error" class="impact-error" role="alert">{{ error }}</p>
    <template v-if="report">
      <section>
        <h3>章节及页面变更 · {{ report.changes.length }}</h3>
        <div class="pair">
          <p>{{ report.baseline.filename }} · <code :title="report.baseline.sha256">{{ report.baseline.sha256.slice(0,16) }}</code></p>
          <p>{{ report.candidate.filename }} · <code :title="report.candidate.sha256">{{ report.candidate.sha256.slice(0,16) }}</code></p>
        </div>
        <p v-if="report.baseline.visual_only || report.candidate.visual_only" class="muted">无文本页按缩略图比较。此类页面不可用作问答证据。</p>
        <details v-for="change in report.changes.slice(0, limit)" :key="change.id" class="change-row">
          <summary>{{ change.id }} · {{ labels[change.kind] }} · {{ (change.after[0] ?? change.before[0]).title }}</summary>
          <div class="pair">
            <div v-for="side in ['before', 'after'] as const" :key="side">
              <strong>{{ side === 'before' ? '基准' : '候选' }}</strong>
              <div v-for="location in change[side]" :key="location.start">
                <p>{{ location.title }} · {{ report.baseline.unit === 'page' ? '页' : '行' }} {{ location.start }}–{{ location.end }}</p>
                <pre v-if="location.preview">{{ location.preview }}</pre>
              </div>
            </div>
          </div>
        </details>
        <button v-if="limit < report.changes.length" type="button" @click="limit += 30">更多变更</button>
      </section>
      <section>
        <h3>涉及的历史引用 · {{ report.history.length }}</h3>
        <p v-if="!report.history.length" class="muted">保留的历史中没有相关引用</p>
        <p v-if="report.history_limited" class="muted">扫描最近 100 个知识库会话。</p>
        <ul>
          <li v-for="(item, n) in report.history" :key="n">
            {{ item.question }} · {{ item.match === 'located' ? item.change_ids.join('、') : '同来源，位置待复核' }}
            <button type="button" @click="openHistory(item.session_id)">打开会话</button>
          </li>
        </ul>
      </section>
      <section>
        <h3>受影响评测题 · {{ report.cases.length }}</h3>
        <p v-if="!report.cases.length" class="muted">没有题目标注命中这些变更位置</p>
        <p v-else class="muted">重跑使用上传的候选文件，判定对照现有题目标注。</p>
        <div v-for="item in caseRows" :key="item.id" class="impact-case">
          <p>{{ item.question }} <small>{{ item.change_ids.join('、') }}</small></p>
          <button type="button" :disabled="working" @click="rerun(item.id)">{{ running === item.id ? '重跑中…' : '重跑此题' }}</button>
          <p v-if="item.error" class="impact-error">{{ item.error }}</p>
          <template v-else-if="item.result">
            <pre class="rerun-answer">{{ item.result.answer }}</pre>
            <p v-if="item.result.judgment" class="muted">{{ item.result.judgment.reason }}</p>
            <p v-else class="muted">模型判定暂不可用</p>
            <details v-if="item.result.hits.length">
              <summary>候选证据</summary>
              <pre v-for="(hit, n) in item.result.hits" :key="n">{{ hit.source_section }}{{ hit.page_start ? ' · 第 ' + hit.page_start + ' 页' : '' }}{{ '\n' + hit.text }}</pre>
            </details>
          </template>
        </div>
      </section>
    </template>
  </dialog>
</template>

<style scoped>
.impact-dialog { position: fixed; inset: 0; margin: auto; padding: 17px; width: min(880px, calc(100% - 24px)); max-height: calc(100% - 24px); color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 8px; }
.impact-dialog::backdrop { background: rgb(0 0 0 / 48%); }
header { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
h2, h3, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 19px; }
h3 { font-size: 15px; }
label, .muted, small { font-size: 13px; }
label { display: grid; gap: 4px; }
button, input, select { font: inherit; font-size: 13px; color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 6px; padding: 5px 8px; }
button { cursor: pointer; }
input, select { width: 100%; }
.primary { color: #fff; background: #175f58; border-color: #175f58; margin-top: 8px; }
.pair { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; }
.pair > * { min-width: 0; overflow-wrap: anywhere; }
.index-summary, form, section { margin-top: 10px; }
section, .impact-case { border-top: 1px solid var(--line); padding-top: 8px; }
section h3 { margin-bottom: 5px; }
summary { cursor: pointer; }
.change-row, .impact-case { padding: 6px 0; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13px; margin: 5px 0; }
ul { margin: 5px 0; padding-left: 18px; }
li { margin-bottom: 5px; }
.muted, small { color: var(--muted); }
.impact-error { color: light-dark(#a83431, #ffaaa4); }
@media (max-width: 530px) { .pair { grid-template-columns: minmax(0,1fr); } }
</style>
