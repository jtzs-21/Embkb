<template>
  <!--
    右侧知识面板。结构和类名沿用 SuperMew 的 KnowledgeContextPanel。

    它装的三块里换掉一块：
      「本次 Agent 运行」的时间线（ExecutionTimeline）→ **检索步骤**
        他要展示的是 Run 的事件流；我们是固定管线，没有 run 事件，
        但每一步走了什么、拿到了什么读数，一样摆得出来。
      「证据置信度」圆环 → **改名叫「最高重排分」**
        它算的一直是最高重排分，但"置信度"读起来像后端有一个"证据够不够"的
        判定，而知识库这条路根本没有相关度门槛——分数低也照样送进 prompt。
        名字改成它实际算的东西，读数不变。
      「引用来源」列表   → 保留
  -->
  <aside class="knowledge-context">
    <div class="context-header">
      <div>
        <span class="panel-eyebrow">Live evidence</span>
        <h2>知识脉络</h2>
      </div>
      <span :class="['context-status', { running: chatStore.busy }]">
        <i :class="chatStore.busy ? 'fa-solid fa-spinner fa-spin' : 'fa-solid fa-circle-check'"></i>
        {{ statusLabel }}
      </span>
    </div>

    <div v-if="!latest" class="context-empty">
      <img :src="brandMark" class="context-empty-illustration" alt="" />
      <h3>{{ chatStore.modeCopy.panelEmptyTitle }}</h3>
      <p>{{ chatStore.modeCopy.panelEmptyLead }}</p>
    </div>

    <template v-else>
      <section class="context-card run-card">
        <div class="context-card-heading">
          <div>
            <strong>检索步骤</strong>
            <small>{{ steps.length }} 步</small>
          </div>
        </div>
        <!--
          图标和耗时**都从后端来**（`rag/steps.py` 的 StepEmitter）。
          这里原先只渲染 label + detail：后端的 `icon` / `stage_elapsed_ms`
          一路推到了前端却没人用，那两列等于白算——而"每步花了多久"正是
          这条时间线存在的意义之一（哪一步慢，一眼看得出）。

          图标是 **emoji 当文本渲染**，不是 Font Awesome class。写成
          `<i :class="s.icon">` 的话 `class="🔍"` 是个合法空元素，不报错、
          图标整列消失。见 ThinkingTrace.vue 同一处注释。
        -->
        <ul class="run-steps">
          <li v-for="(s, i) in steps" :key="i">
            <span class="run-step-icon">{{ s.icon || '▶' }}</span>
            <span class="run-step-label">{{ s.label }}</span>
            <span v-if="s.detail" class="run-step-detail">{{ s.detail }}</span>
            <span
              v-if="s.stage_elapsed_ms != null || s.elapsed_ms != null"
              class="run-step-time"
            >
              {{ formatElapsed(s.stage_elapsed_ms ?? s.elapsed_ms ?? 0) }}
            </span>
          </li>
        </ul>
      </section>

      <section class="context-card confidence-card">
        <div
          class="confidence-ring"
          :class="{ none: confidence === null }"
          :style="confidence !== null ? { '--confidence': confidence + '%' } : {}"
        >
          <strong>{{ confidence === null ? '—' : confidence + '%' }}</strong>
        </div>
        <div>
          <strong>最高重排分</strong>
          <p>{{ confidenceDescription }}</p>
        </div>
      </section>

      <div class="context-section-heading">
        <strong>引用来源</strong>
        <span>{{ sources.length ? sources.length + ' 个片段' : '暂无引用' }}</span>
      </div>

      <div v-if="sources.length" class="context-sources">
        <button
          v-for="(source, index) in sources.slice(0, 5)"
          :key="source.filename + index"
          type="button"
          class="context-source-card"
          @click="$emit('cite-click', msgIndex, source.citation_id ?? index + 1)"
        >
          <span class="context-file-icon"><i class="fa-regular fa-file-lines"></i></span>
          <span class="context-source-copy">
            <strong>{{ shortName(source.filename) }}</strong>
            <small>#{{ source.citation_id ?? index + 1 }}</small>
          </span>
          <!-- 分数未知（重排未运行）显示 —，不写 0.000 ——
               0 是合法的重排分，拿它当"没有"等于说这条完全不相关 -->
          <span v-if="source.rerank_score != null" class="context-source-score">
            {{ source.rerank_score.toFixed(3) }}
          </span>
          <span v-else class="context-source-score none" title="重排未运行，分数未知">—</span>
        </button>
      </div>

      <div v-else class="context-no-sources">
        <i :class="chatStore.busy ? 'fa-solid fa-spinner fa-spin' : 'fa-solid fa-route'"></i>
        <span>{{ noSourcesText }}</span>
      </div>
    </template>
  </aside>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useChatStore } from '@/stores/chat';
import brandMark from '@/assets/images/brand.svg';

defineEmits<{
  (e: 'cite-click', msgIndex: number, chunkIndex: number): void;
}>();

const chatStore = useChatStore();

/**
 * 最后一条 AI 消息——面板显示的就是它那一轮的结果。
 *
 * **不能要求 m.text 非空**：检索期间那条消息正文还是空的，
 * 按 text 过滤会把它跳过去、拿上一轮的结果来充数，
 * 于是整段检索期面板上显示的是**上一次提问**的步骤和引用。
 * 排除的只有报错消息——那种没有检索读数可显示。
 */
const latest = computed(() => {
  const bots = chatStore.messages.filter(m => !m.isUser && !m.isError);
  return bots[bots.length - 1] ?? null;
});
const msgIndex = computed(() => chatStore.messages.indexOf(latest.value as never));

const trace = computed(() => latest.value?.ragTrace ?? null);

const steps = computed(() => latest.value?.ragSteps ?? []);

/** 耗时统一成一位小数秒——和 ThinkingTrace 的写法保持一致 */
const formatElapsed = (ms: number) => `${(ms / 1000).toFixed(1)}s`;

const sources = computed(() => trace.value?.retrieved_chunks ?? []);

/**
 * 没有引用时那句话。
 *
 * 必须区分「还在跑」和「跑完了确实没有」：引用要等收尾帧才到，
 * 检索和生成那几十秒里 sources 一直是空的。原先一律写「这一轮没有
 * 可引用的证据」，等于在证据正被使用的时候宣布没有证据。
 *
 * （原先还有一个 `trace.tool_used === false → 未调用知识库` 的分支，
 *   但后端从来不写这个字段，那一支永远轮不到，已删。）
 *
 * **第三种情况：拒答。** 后端评了证据、判定不足以回答时，会把引用清空。
 * 那时写「没有检索到可引用的片段」是**错的**——检索到了，只是判定不够。
 * 两句话对用户的含义完全不同：前者是"知识库里没这内容"，
 * 后者是"知识库里有相关内容但对不上你的问题"，后者会让人想去改问法。
 */
const noSourcesText = computed(() => {
  if (chatStore.busy) return '检索结果还没回来…';
  if (latest.value?.verdict === 'clarify') {
    return '请先补充问题中的关键条件，确认后继续检索。';
  }
  if (latest.value?.verdict === 'no_knowledge') {
    return '证据不足以回答——检索到了一些片段，但都不足以支撑答案。';
  }
  /*
    **第三种情况：这条路有过程、但没有引用明细**（Dify 多智能体）。
    Dify 会回传步骤（它在调哪个子专家），却不返回引用——它内部查了什么、
    命中了哪几段，接口上拿不到。

    这种情况**不能说「没有检索到可引用的片段」**：它确实检索了，只是
    明细没给我们。两句话对用户的含义完全不同——前者是"库里没这内容"，
    后者是"服务没告诉我"，后者不该让人去怀疑知识库。
  */
  if (latest.value?.ragSteps?.length) {
    return '这条路不返回引用明细（由外部服务编排），过程看上面的步骤。';
  }
  return '这一轮没有检索到可引用的片段。';
});

const statusLabel = computed(() => {
  if (chatStore.busy) return '检索中';
  if (!latest.value) return '待命';
  if (latest.value.verdict === 'clarify') return '等待补充';
  return '已完成';
});

const confidence = computed<number | null>(() => {
  const scores = sources.value
    .map(s => s.rerank_score)
    .filter((s): s is number => s != null);
  return scores.length ? Math.round(Math.max(...scores) * 100) : null;
});

/**
 * 环里那个数字的说明。
 *
 * **原先按 80 / 50 分档说「很高 / 中等 / 偏低」，2026-09-19 撤掉了**：
 * 量过 60 问的重排分分布，相关片段和无关片段**高度重叠**（中位 0.754 vs 0.558），
 * 没有任何阈值能把两边分开。既然分开不，就不能拿这个分去说"高/低"——
 * 那是在描述一个测不准的量。数字照显示（它确实是本批最高的那个），措辞只讲事实。
 *
 * 圆环百分比同理：它只是"本批最高分 × 100"，**不是置信度**，更不表示回答可信。
 * （名字早先从「置信度」改成「最高重排分」就是为了这个。）
 */
const confidenceDescription = computed(() => {
  const c = confidence.value;
  if (c === null) {
    return sources.value.length ? '重排未运行，分数未知' : '还没有证据';
  }
  return '本批最高的一条。这个分数只用于排序——实测它区分不出相关与无关（两组分布重叠），别当合格线看';
});

const shortName = (s: string) => {
  const parts = s.split('/');
  return parts.length > 1 ? parts[parts.length - 1] : s;
};
</script>

<style scoped>
.run-steps { display: grid; gap: 6px; }
.run-steps li {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 7px;
  font-size: var(--font-caption);
}
.run-step-icon {
  flex: none;
  width: 1.15em;
  text-align: center;
}
.run-step-label { color: var(--text-soft); }
.run-step-detail {
  margin-left: auto;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.run-step-time {
  flex: none;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
/* 分数未知时不画环——画个 0% 的环等于说"证据完全不可信" */
.confidence-ring.none { background: none; border: 1px dashed var(--line-strong); color: var(--muted); }
.context-source-score.none { color: var(--muted-strong); }

.context-empty-illustration {
  width: 96px;
  height: 96px;
}
</style>
