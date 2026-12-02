<script setup lang="ts">
import { computed, ref } from 'vue'
import { compareLab, getLabCases, type LabRun } from '@/utils/kb'

const dialog = ref<HTMLDialogElement>()
const catalog = ref<Awaited<ReturnType<typeof getLabCases>>>()
const selected = ref('')
const variant = ref('hybrid_no_merge')
const domain = ref('')
const failedOnly = ref(false)
const topK = ref(5)
const busy = ref(false)
const error = ref('')
const results = ref<LabRun>()
const factStatus = { covered: '已覆盖', missing: '未覆盖', contradicted: '矛盾', ungraded: '未判定' }
const behaviors: Record<string, string> = { answer: '回答', clarify: '追问', refuse: '拒答', no_knowledge: '资料不足' }
const domains = computed(() => [...new Set(catalog.value?.cases.map(item => item.domain) ?? [])])
const cases = computed(() => catalog.value?.cases.filter(item =>
  (!domain.value || item.domain === domain.value) && (!failedOnly.value || item.prior_failed),
) ?? [])

function chooseDomain() {
  selected.value = cases.value[0]?.id ?? ''
}

async function open() {
  dialog.value?.showModal()
  if (catalog.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    catalog.value = await getLabCases()
    chooseDomain()
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

async function run() {
  if (busy.value || !selected.value) return
  busy.value = true
  error.value = ''
  results.value = undefined
  try { results.value = await compareLab(selected.value, variant.value, topK.value) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

function showFraction(value: number | null | undefined) {
  return value == null ? '—' : `${Math.round(value * 100)}%`
}

function saveComparison() {
  if (!results.value) return
  const url = URL.createObjectURL(new Blob([JSON.stringify(results.value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'rag-ab-' + results.value.case_id + '.json'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <button type="button" class="rag-lab-trigger" aria-haspopup="dialog" @click="open">
    <i class="fa-solid fa-flask-vial" aria-hidden="true" /> A/B 实验
  </button>
  <dialog ref="dialog" class="rag-lab" aria-labelledby="rag-lab-title">
    <header>
      <h2 id="rag-lab-title">RAG 实验台</h2>
      <button type="button" aria-label="关闭 RAG 实验台" title="关闭" @click="dialog?.close()"><i class="fa-solid fa-xmark" aria-hidden="true" /></button>
    </header>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="!catalog && busy" aria-live="polite">加载题库中…</p>
    <form v-if="catalog" @submit.prevent="run">
      <div class="lab-fields">
        <label>方向
          <select v-model="domain" :disabled="busy" @change="chooseDomain">
            <option value="">全部</option>
            <option v-for="item in domains" :key="item">{{ item }}</option>
          </select>
        </label>
        <label class="case-select">题目
          <select v-model="selected" :disabled="busy" required>
            <option v-for="item in cases" :key="item.id" :value="item.id">{{ item.question }}</option>
          </select>
        </label>
        <label>右侧策略
          <select v-model="variant" :disabled="busy">
            <option v-for="method in catalog.methods" :key="method.id" :value="method.id">{{ method.label }}</option>
          </select>
        </label>
        <label>Top K
          <input type="number" min="1" max="10" step="1" v-model.number="topK" :disabled="busy" required />
        </label>
      </div>
      <div class="lab-actions">
        <label v-if="catalog.cases.some(item => item.prior_failed)" class="failed-filter">
          <input type="checkbox" v-model="failedOnly" :disabled="busy" @change="chooseDomain" /> 上轮未通过的题
        </label>
        <p class="muted">左侧固定混合检索。共用索引与生成模板。</p>
        <button class="primary" type="submit" :disabled="busy || !selected">{{ busy ? '实验运行中…' : '运行对照' }}</button>
      </div>
    </form>
    <template v-if="results">
      <div class="run-summary lab-actions">
        <div>
          <strong>{{ results.question }}</strong>
          <p v-if="results.query !== results.question" class="muted">固定检索词：{{ results.query }}</p>
          <p class="muted">题库 {{ results.dataset_version }} · 索引 {{ results.index_generation }} · {{ results.model }} · @{{ results.top_k }} · 预期{{ behaviors[results.expected_behavior] }}</p>
        </div>
        <button type="button" @click="saveComparison"><i class="fa-solid fa-download" aria-hidden="true" /> 导出结果</button>
      </div>
      <div class="lab-grid">
        <section v-for="(arm, i) in [results.baseline, results.variant]" :key="arm.method" class="lab-arm" :data-method="arm.method">
          <h3>{{ i ? 'B' : 'A' }} · {{ arm.label }}</h3>
          <p v-if="arm.error" class="error">{{ arm.error }}</p>
          <template v-else>
            <dl class="lab-metrics">
              <div><dt>首字</dt><dd>{{ arm.first_answer_ms == null ? '—' : arm.first_answer_ms + ' ms' }}</dd></div>
              <div><dt>检索</dt><dd>{{ arm.retrieval_ms }} ms</dd></div>
              <div><dt>章节命中</dt><dd>{{ showFraction(arm.retrieval_metrics?.section_hit) }}</dd></div>
              <div><dt>证据覆盖</dt><dd>{{ showFraction(arm.retrieval_metrics?.evidence_coverage) }}</dd></div>
              <div><dt>关键事实</dt><dd v-if="arm.fact_coverage?.graded">{{ arm.fact_coverage.covered }} / {{ arm.fact_coverage.total }}</dd><dd v-else>—</dd></div>
            </dl>
            <p v-if="arm.trace.rerank_fallback_applied" class="error">重排降级 · {{ arm.trace.rerank_error_code ?? '服务暂不可用' }}</p>
            <h4>最终回答 <small>{{ behaviors[arm.verdict ?? ''] }}</small></h4>
            <pre class="lab-answer">{{ arm.answer }}</pre>
            <details v-if="arm.fact_coverage">
              <summary>逐项关键事实 · 判定 {{ arm.fact_coverage.graded }} / {{ arm.fact_coverage.total }}</summary>
              <ul><li v-for="(fact, n) in arm.fact_coverage.facts" :key="n">{{ factStatus[fact.status] }} · {{ fact.fact }}</li></ul>
            </details>
            <details open>
              <summary>召回片段 · {{ arm.retrieved?.length ?? 0 }}</summary>
              <div v-for="(hit, n) in arm.retrieved" :key="n" class="lab-passage">
                <strong>#{{ n + 1 }} {{ hit.source }}</strong>
                <small v-if="hit.page_start"> · 第 {{ hit.page_start }} 页</small>
                <pre>{{ hit.text }}</pre>
              </div>
            </details>
            <details>
              <summary>送入生成的证据 · {{ arm.evidence?.length ?? 0 }}</summary>
              <div v-for="(hit, n) in arm.evidence" :key="n" class="lab-passage">
                <strong>[{{ hit.citation_id ?? n + 1 }}] {{ hit.source }}</strong>
                <pre>{{ hit.text }}</pre>
              </div>
            </details>
          </template>
        </section>
      </div>
    </template>
  </dialog>
</template>

<style scoped>
.rag-lab { position: fixed; inset: 0; margin: auto; padding: 17px; width: min(1100px, calc(100% - 24px)); max-height: calc(100% - 24px); color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 8px; }
.rag-lab::backdrop { background: rgb(0 0 0 / 48%); }
header, .lab-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
h2, h3, h4, p, dt, dd { margin: 0; letter-spacing: 0; }
h2 { font-size: 19px; } h3 { font-size: 16px; } h4 { font-size: 14px; }
form, .run-summary { margin: 10px 0; }
.lab-fields { display: grid; grid-template-columns: minmax(80px,1fr) minmax(0,3fr) minmax(0,2fr) 75px; gap: 8px; align-items: end; }
.lab-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px; }
.lab-grid > * { min-width: 0; overflow-wrap: anywhere; border-top: 1px solid var(--line); padding-top: 9px; }
.lab-actions { margin-top: 8px; }
label { display: grid; gap: 4px; min-width: 0; font-size: 13px; }
button, input, select { font: inherit; font-size: 13px; color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 6px; padding: 5px 8px; }
button { cursor: pointer; }
input, select { width: 100%; }
.failed-filter { display: flex; align-items: center; gap: 5px; }
.failed-filter input { width: auto; }
.primary { color: #fff; background: #175f58; border-color: #175f58; }
.lab-metrics { display: flex; flex-wrap: wrap; gap: 6px 13px; margin: 6px 0; }
dt, small, .muted { color: var(--muted); font-size: 12px; }
dd { font-size: 13px; font-variant-numeric: tabular-nums; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13px; margin: 5px 0; max-height: 260px; overflow: auto; }
details, .lab-passage { border-top: 1px solid var(--line); padding: 5px 0; font-size: 13px; }
summary { cursor: pointer; }
ul { margin: 4px 0; padding-left: 18px; }
.error { color: light-dark(#a83431, #ffaaa4); }
@media (max-width: 690px) {
  .lab-grid, .lab-fields { grid-template-columns: minmax(0, 1fr); }
  .rag-lab { padding: 12px; }
}
</style>
