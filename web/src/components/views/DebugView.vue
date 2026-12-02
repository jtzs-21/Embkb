<script setup lang="ts">
/**
 * 检索调试：直接看检索命中了什么、分数多少、管线中间发生了什么。
 *
 * 这个视图存在的理由，是回答不准时不用瞎猜：
 *   片段相关但答偏了 → 问题在提示词，不在检索
 *   片段本身就不对   → 才去查切分 / 嵌入 / 检索配置
 *
 * 两处依赖后端如实回报，缺一不可：
 *  - 向量分：只被关键词命中的片段没有向量分，后端返回 null，这里显示「—」
 *  - trace：重排到底跑没跑、合并替换了几块，片段列表本身看不出来
 */
import { computed, onMounted, ref } from 'vue'
import { ragDebug } from '@/utils/kb'
import type { DebugHit, RetrievalTrace } from '@/utils/kb'
import { KB_MODES, kbModeFlags, retrievalModeLabel, type KbMode } from '@/stores/chat'
import ViewHeader from '@/components/ViewHeader.vue'
import RagLab from './RagLab.vue'

const question = ref('')
const topK = ref(5)
const useRerank = ref(true)
/**
 * 检索策略。**故意和「知识库问答」那一栏的状态分开存**：这一页是实验台，
 * 你在这里试什么不该悄悄改变产品里实际用哪条管线——那边默认的那条才是
 * 评测最优的，而这边正是用来验证"别的策略到底差多少"的。
 *
 * 选项表和那边共用（store 里的 KB_MODES），只是状态各存各的。
 */
const mode = ref<KbMode>('hybrid')
const busy = ref(false)
const error = ref('')
const hits = ref<DebugHit[]>([])
const trace = ref<RetrievalTrace | null>(null)
const asked = ref('')
const input = ref<HTMLInputElement | null>(null)

/**
 * 向量分数这一列到底有没有信息。
 *
 * 混合检索里只被关键词（BM25）命中的片段本来就没有向量分，后端返回 null。
 * 如果这一批全是这种，整列都是空的，就不显示这一列。
 */
const vectorUsable = computed(() => hits.value.some(h => h.score !== null))

const beforeRank = computed(() => {
  const sorted = [...hits.value]
    .filter(h => h.score !== null)
    .sort((a, b) => (b.score as number) - (a.score as number))
  const m = new Map<DebugHit, number>()
  sorted.forEach((h, i) => m.set(h, i))
  return m
})

function movement(h: DebugHit, idx: number): { dir: 'up' | 'down' | 'same'; delta: number } {
  if (!useRerank.value || h.score === null) return { dir: 'same', delta: 0 }
  const before = beforeRank.value.get(h)
  if (before === undefined) return { dir: 'same', delta: 0 }
  const delta = before - idx
  return { dir: delta > 0 ? 'up' : delta < 0 ? 'down' : 'same', delta: Math.abs(delta) }
}


async function run() {
  const q = question.value.trim()
  if (!q || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const r = await ragDebug(q, useRerank.value, topK.value, kbModeFlags(mode.value))
    hits.value = r.hits
    trace.value = r.trace ?? null
    asked.value = r.question
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    hits.value = []
    trace.value = null
  } finally {
    busy.value = false
  }
}

/** trace 里挑几项值得摆在明面上的读数。不渲染整个 trace——
    那是一坨给机器看的键值，人读不出重点。 */
const summary = computed(() => {
  const t = trace.value
  if (!t) return []
  const rows: { label: string; value: string; warn?: boolean }[] = []
  const modeText = retrievalModeLabel(t.retrieval_mode as string | undefined)
  if (modeText) rows.push({ label: '检索模式', value: modeText })
  if (t.recall_count !== undefined) rows.push({ label: '召回候选', value: `${t.recall_count} 条` })
  if (t.auto_merge_replaced_chunks) {
    rows.push({ label: '父块合并', value: `替换 ${t.auto_merge_replaced_chunks} 块 · ${t.auto_merge_steps} 跳` })
  }
  if (t.rerank_fallback_applied) {
    rows.push({ label: '重排', value: `未运行（${t.rerank_error_code ?? '降级'}）`, warn: true })
  } else if (t.rerank_applied) {
    rows.push({ label: '重排', value: `已运行 · 载荷 ${t.rerank_payload_characters ?? 0} 字` })
  }
  return rows
})

onMounted(() => input.value?.focus())
</script>

<template>
  <div class="view">
    <ViewHeader title="检索调试" hint="看召回片段、分数，以及管线中间发生了什么">
      <template #actions><RagLab /></template>
    </ViewHeader>

    <form class="controls" @submit.prevent="run">
      <label class="field">
        <i class="fa-solid fa-magnifying-glass" aria-hidden="true" />
        <input ref="input" v-model="question" type="text" placeholder="输入要排查的问题…" />
      </label>
      <label class="opt">
        <input v-model="useRerank" type="checkbox" />
        <span>重排</span>
      </label>
      <label class="opt">
        <span>条数</span>
        <input v-model.number="topK" type="range" min="1" max="10" class="range" />
        <span class="num val">{{ topK }}</span>
      </label>
      <!--
        检索策略。**只检索、不生成**，所以这一页是比策略最干净的地方——
        同一个问题换策略各跑一次，片段和分数的差异就是策略本身的差异，
        不掺生成层（混进去就分不清是检索的功劳还是提示词的功劳）。

        关掉重排时这一排没意义（那时走纯向量，没有重排分可比），置灰。
      -->
      <span class="chip chip-pass segmented mode-switch" role="group" aria-label="选择检索策略">
        <button
          v-for="opt in KB_MODES"
          :key="opt.key"
          type="button"
          :class="['segmented-opt', { active: mode === opt.key }]"
          :disabled="busy || !useRerank"
          :title="opt.hint"
          @click="mode = opt.key"
        >
          {{ opt.label }}
        </button>
      </span>
      <button class="btn-primary" type="submit" :disabled="busy || !question.trim()">
        <i class="fa-solid fa-magnifying-glass" aria-hidden="true" />
        <span>{{ busy ? '检索中…' : '检索' }}</span>
      </button>
    </form>

    <div class="stream">
      <p v-if="error" class="err">
        <i class="fa-solid fa-triangle-exclamation" aria-hidden="true" /><span>{{ error }}</span>
      </p>

      <div v-else-if="!hits.length" class="empty">
        <p class="lead">
          输入一个问题，这里会列出检索命中的每个片段：它的向量相似度、重排分数，
          以及重排把它的名次挪动了多少——一眼看出哪条被顶上来、哪条被压下去。
        </p>
        <p class="note">
          回答不准时先看这里——<strong>片段相关但答偏了</strong>，问题在提示词；
          <strong>片段本身就不对</strong>，才需要查切分、嵌入或检索配置。
        </p>
        <details class="fold legend">
          <summary>分数怎么看</summary>
          <div class="legend-body">
            <!--
              这里原先是一张三档表（≥0.80 相关度高 / ≥0.50 中等 / <0.50 偏低）。
              **2026-09-19 实测后撤掉了**——那三档站不住，见 utils/kb.ts 里的记录。
              留在页面上比不写更糟：用户会拿它当合格线，而它测不准。
            -->
            <p class="note">
              分数<strong>只用来排序</strong>，不是合格线。实测（60 问评测集）相关片段与
              无关片段的重排分<strong>分布高度重叠</strong>：相关的中位 0.754、无关 0.558，
              中间那一大段两边都有。卡在 0.30 会让 89.7% 的无关片段照样过关，
              卡在 0.80 会误杀 57.4% 的相关片段——怎么定都不对，所以不再分档、也不上色。
            </p>
            <p class="note">
              分数低 ≠ 这条没用：检索这条路<strong>没有相关度门槛</strong>，分再低也照样送进
              prompt 生成，后端不存在"超限就拒答"的逻辑。要判断召回好不好，看上面那几行的
              名次升降和召回读数，或者直接看「检索过程」里的证据评分。
            </p>
            <dl>
              <dt><span class="lg none" /><span>—</span></dt>
              <dd>没测到分数（重排未运行，或这条只被关键词命中）——<strong>不等于 0 分</strong></dd>
            </dl>
          </div>
        </details>
      </div>

      <template v-else>
        <div class="sum">
          <span class="q">{{ asked }}</span>
          <span class="meta num">{{ hits.length }} 条命中</span>
        </div>

        <ul v-if="summary.length" class="trace">
          <li v-for="r in summary" :key="r.label" :class="{ warn: r.warn }">
            <span class="tk">{{ r.label }}</span>
            <span class="tv">{{ r.value }}</span>
          </li>
        </ul>

        <p class="gap">
          名次升降是拿<strong>向量相似度</strong>排出的「重排前名次」对比现在的位置：
          <span class="mk up"><i class="fa-solid fa-arrow-up" aria-hidden="true" />n</span> 是被重排提上来的，
          <span class="mk down"><i class="fa-solid fa-arrow-down" aria-hidden="true" />n</span> 是被压下去的。
          只被关键词命中的片段没有向量分，向量那列显示 <code>—</code>，也不参与升降。
        </p>

        <ol class="hits">
          <li v-for="(h, i) in hits" :key="i" class="hit">
            <div class="rank">
              <span class="pos num">{{ i + 1 }}</span>
              <span
                v-if="movement(h, i).dir !== 'same'"
                class="move" :class="movement(h, i).dir"
                :title="`重排前第 ${(beforeRank.get(h) ?? i) + 1} 位`"
              >
                <i
                  :class="movement(h, i).dir === 'up' ? 'fa-solid fa-arrow-up' : 'fa-solid fa-arrow-down'"
                  aria-hidden="true"
                />
                <span class="num">{{ movement(h, i).delta }}</span>
              </span>
            </div>

            <div class="content">
              <div class="head">
                <span class="src" :title="h.source">{{ h.source }}</span>
                <span class="scores">
                  <span v-if="vectorUsable" class="sc" title="向量相似度（重排前的排序依据）">
                    <em>向量</em>
                    <b v-if="h.score !== null" class="num">{{ h.score.toFixed(3) }}</b>
                    <b v-else class="num none" title="这条只被关键词命中，没有向量分">—</b>
                  </span>
                  <span
                    v-if="h.rerank_score !== null"
                    class="sc"
                    title="重排分数。排序依据，但不是合格线——实测相关与无关片段的分布高度重叠"
                  >
                    <em>重排</em><b class="num">{{ h.rerank_score.toFixed(3) }}</b>
                  </span>
                  <span v-else class="sc off"><em>重排</em><b>—</b></span>
                  <span v-if="h.merged" class="chip chip-info" title="这一条是合并出来的：同一父块下的多个叶块并成了一个">
                    <i class="fa-solid fa-layer-group" aria-hidden="true" />
                    并 {{ h.merged_child_count }}
                  </span>
                  <span class="len num" :title="`片段长度 ${h.text_length} 字`">{{ h.text_length }}字</span>
                </span>
              </div>
              <p class="text">{{ h.text }}</p>
            </div>
          </li>
        </ol>
      </template>
    </div>
  </div>
</template>

<style scoped>
.view { display: flex; flex-direction: column; height: 100%; min-width: 0; }

.controls {
  display: flex;
  align-items: center;
  gap: var(--sp-5);
  flex-wrap: wrap;
  max-width: 980px;
  margin: 0 var(--sp-6) var(--sp-3);
  padding: var(--sp-3);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
}
.field { flex: 1; min-width: 220px; }
.opt {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--text-soft);
  font-size: var(--font-small);
  cursor: pointer;
}
.opt input[type="checkbox"] { accent-color: var(--accent); cursor: pointer; }
.range { width: 100px; accent-color: var(--accent); cursor: pointer; }
.val { color: var(--text-soft); font-weight: 700; min-width: 1.2em; }

.stream { flex: 1; overflow-y: auto; padding: 0 var(--sp-6) var(--sp-8); }

/* ---- 空状态 ---- */
.empty { max-width: 72ch; margin-top: var(--sp-4); }
.lead { margin: 0; color: var(--text-soft); font-size: var(--font-body); line-height: 1.75; }
.note {
  margin: var(--sp-4) 0 0;
  padding-top: var(--sp-3);
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: var(--font-small);
  line-height: 1.7;
}
.note strong { color: var(--text-soft); font-weight: 600; }

.legend { margin-top: var(--sp-4); }
.legend-body { padding: 0 var(--sp-3) var(--sp-3); }
.legend dl { display: grid; grid-template-columns: max-content 1fr; gap: 9px var(--sp-4); margin: 0; }
.legend dt { display: flex; align-items: center; gap: var(--sp-2); color: var(--text-soft); font-size: var(--font-small); }
.legend dd { margin: 0; color: var(--muted); font-size: var(--font-small); line-height: 1.6; }
.legend dd strong { color: var(--text-soft); font-weight: 600; }
.lg { width: 20px; height: 3px; border-radius: 1px; flex: none; }
.lg.none { background: var(--line-strong); }

.err {
  display: flex;
  gap: var(--sp-2);
  align-items: center;
  padding: var(--sp-3);
  color: var(--danger);
  border: 1px dashed var(--danger);
  border-radius: var(--radius-md);
}

/* ---- 结果 ---- */
.sum {
  display: flex;
  align-items: baseline;
  gap: var(--sp-3);
  padding-bottom: var(--sp-3);
  margin-bottom: var(--sp-3);
  border-bottom: 1px solid var(--line);
}
.sum .q { color: var(--text); font-size: var(--font-body); font-weight: 600; }
.sum .meta { margin-left: auto; color: var(--muted); font-size: var(--font-small); }

.trace {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-2) var(--sp-4);
  margin: 0 0 var(--sp-4);
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
}
.trace li { display: flex; align-items: baseline; gap: 6px; font-size: var(--font-small); }
.trace .tk { color: var(--muted); }
.trace .tv { color: var(--text-soft); font-weight: 600; }
.trace li.warn .tv { color: var(--warning); }

/* 数据缺口要说出来，不能让用户以为是 0 分 */
.gap {
  margin: 0 0 var(--sp-4);
  padding: var(--sp-2) var(--sp-3);
  color: var(--muted);
  background: var(--surface-soft);
  border-radius: var(--radius-md);
  font-size: var(--font-small);
  line-height: 1.65;
}
.gap code {
  padding: 0 3px;
  border-radius: 2px;
  color: var(--text-soft);
  background: var(--surface);
  font-family: var(--font-mono);
  font-size: 0.9em;
}
.gap strong { color: var(--text-soft); font-weight: 600; }
.gap .mk { display: inline-flex; align-items: center; gap: 2px; font-weight: 700; }
.gap .mk.up { color: var(--success); }
.gap .mk.down { color: var(--muted); }

.hits { display: flex; flex-direction: column; gap: var(--sp-2); }
.hit {
  display: flex;
  gap: var(--sp-4);
  padding: var(--sp-3);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  transition: border-color var(--t-tap) var(--ease), background var(--t-tap) var(--ease);
}
.hit:hover { border-color: var(--line-strong); background: var(--surface-soft); }

.rank { flex: none; width: 38px; display: flex; flex-direction: column; align-items: center; gap: 2px; }
.pos { color: var(--muted); font-size: var(--font-body); font-weight: 700; }
.move { display: inline-flex; align-items: center; gap: 2px; font-size: 10px; font-weight: 700; }
.move i { font-size: 9px; }
.move.up { color: var(--success); }
.move.down { color: var(--muted); }

.content { min-width: 0; flex: 1; }
.head { display: flex; align-items: center; gap: var(--sp-3); margin-bottom: 5px; flex-wrap: wrap; }
.src {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--text-soft);
  font-size: var(--font-small);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scores { display: flex; align-items: center; gap: var(--sp-3); flex: none; }
.sc { display: inline-flex; align-items: baseline; gap: 4px; font-size: var(--font-small); }
.sc em { font-style: normal; color: var(--muted); }
.sc b { color: var(--text-soft); font-weight: 700; }
.sc.off b, .sc b.none { color: var(--muted-strong); font-weight: 400; }
.len { color: var(--muted-strong); font-size: var(--font-micro); }

.text {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  color: var(--muted);
  font-size: var(--font-small);
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

@media (max-width: 720px) {
  .controls { margin: 0 var(--sp-4) var(--sp-2); gap: var(--sp-3); }
  .stream { padding: 0 var(--sp-4) var(--sp-6); }
}
</style>
