<template>
  <!--
    「检索过程」折叠块：把这一轮管线中间发生了什么摊开。
    结构和类名沿用 SuperMew 的 RetrievalTraceDetails（message-meta /
    reasoning-details / trace-line）。

    只保留**我们后端真的会填**的字段。他那版还渲染一长串我们没有的：
    工具调用、HITL 续跑、歧义、检索目标、候选池配置……那些字段在我们永远是
    undefined，留着就是永远不显示的死分支。

    **「证据评分」那一支现在补回来了**：原先砍掉它是因为后端确实没有这个阶段，
    字段永远为空。现在 `rag/grading.py` 真的会评「相关性 / 够不够答」，
    `verdict` 也真的会因此变成 no_knowledge——这块不回显的话，
    用户只会看到一个结果（被拒了），看不到**为什么**。

    片段列表看不出「这次重排其实没跑成」，但这里写着 rerank_fallback_applied。
    这就是它存在的理由。

    **步骤时间线也放进来了**（原先只有右侧面板有）。
  -->
  <div v-if="msg.ragTrace" class="message-meta">
    <details class="reasoning-details">
      <summary>检索过程</summary>
      <div class="reasoning-content">
        <!--
          这一轮实际走过的步骤（时间线）。

          原先它只长在右侧「知识脉络」面板里，而那块面板**只显示最后一条回答**的
          步骤——往上翻看历史轮次时，过程就没了。步骤本来就存在每条消息自己身上
          （`ragSteps`），这里把它跟读数放在一起，每一轮的过程才是可回溯的。

          样式直接用 main.css 里的 `.thinking-trace-*`——也就是生成期间
          ThinkingTrace 用的**同一套**（左侧一条竖轨 + 图标 + 文案 + 耗时）。
          这样"等待时看着它一步步走"和"事后回看"长得完全一样，是同一批步骤。

          **没另写一套**，也**没**用 main.css 里那套 `.run-timeline` 点线样式：
          试过了，圆点是实心 accent 色、行高 39px，一次列十来步会有小半屏全是
          大红点，而那条连接线用的是 `--line-strong`，淡到几乎看不见——
          看着不像时间线，像一堆大圆点。
        -->
        <div v-if="steps.length" class="thinking-trace-lines">
          <div v-for="(s, i) in steps" :key="i" class="thinking-trace-line">
            <!--
              图标是 **emoji，当文本渲染**，不是 Font Awesome class。
              写成 `<i :class="s.icon">` 的话 `class="🔍"` 是个合法空元素，
              不报错、整列图标消失。同一处坑在 ThinkingTrace 和
              KnowledgeContextPanel 里都记着。默认值同理用 emoji 的 ▶。
            -->
            <span class="thinking-trace-icon">{{ s.icon || '▶' }}</span>
            <span class="thinking-trace-label">{{ s.label }}</span>
            <span v-if="s.detail" class="thinking-trace-detail">{{ s.detail }}</span>
            <!--
              耗时优先"这一步花了多久"（stage_elapsed_ms），没有才退回累计。
              一步步看的时候想知道的是"刚才那步卡了多久"，不是"总共过了多久"。
            -->
            <span
              v-if="s.stage_elapsed_ms != null || s.elapsed_ms != null"
              class="thinking-trace-time"
            >
              {{ formatElapsed(s.stage_elapsed_ms ?? s.elapsed_ms ?? 0) }}
            </span>
          </div>
        </div>

        <div v-if="t.retrieval_mode" class="trace-line">
          检索模式：{{ retrievalModeLabel(String(t.retrieval_mode)) }}
        </div>
        <div v-if="t.scope_version" class="trace-line">资料包版本：{{ t.scope_version }}</div>
        <div v-else-if="t.index_generation" class="trace-line">索引版本：{{ t.index_generation }}</div>

        <div v-if="funnel" class="trace-line trace-funnel">{{ funnel }}</div>

        <div v-if="t.auto_merge_threshold" class="trace-line">
          合并阈值：{{ t.auto_merge_threshold }}
        </div>
        <div v-if="t.auto_merge_replaced_chunks" class="trace-line">
          合并替换片段：{{ t.auto_merge_replaced_chunks }}
        </div>
        <div v-if="t.auto_merge_steps" class="trace-line">
          合并轮次：{{ t.auto_merge_steps }}
        </div>
        <!--
          **字段不存在 ≠ 值为 0**。原来这里是无条件 v-else，于是后端没报这个
          字段时（Agent 那条路一度如此），界面上会写死一句「合并：本轮没有触发」
          ——而步骤栏里明明白白写着「父块合并完成，替换 4 块」。同一个事实，
          上下两处说法相反。
          标准 RAG 那条路 `_auto_merge` 总会写这个字段（没触发时是 0），
          所以那句文案对它成立；对"压根没报"的情况，正确做法是**什么都不说**。
        -->
        <div v-else-if="'auto_merge_steps' in t" class="trace-line">合并：本轮没有触发</div>

        <!-- 重排那块：跑成了报载荷大小，没跑成报降级原因。
             「没跑成」必须显式说出来——否则用户会以为这个是重排过的顺序。 -->
        <div v-if="t.rerank_fallback_applied" class="trace-line trace-warn">
          重排：<strong>未运行</strong>（{{ t.rerank_error_code || '服务降级' }}），
          当前顺序是融合结果
        </div>
        <div v-else-if="t.rerank_applied" class="trace-line">
          重排：已运行
          <span v-if="t.rerank_payload_characters">
            · 载荷 {{ t.rerank_payload_characters }} 字
          </span>
          <span v-if="t.rerank_truncated_document_count">
            · 截断 {{ t.rerank_truncated_document_count }} 条
          </span>
        </div>
        <div v-else-if="t.rerank_enabled === false" class="trace-line">重排：本次关闭</div>

        <!--
          证据评分：这一轮"检索到的东西到底能不能回答"的判断。
          没有这一段，「被拒答」就是个没头没尾的结果——用户不知道是
          检索没命中，还是命中了但判定不够（这两件事的处理方式完全不同）。
        -->
        <div v-if="t.complexity" class="trace-line">
          问题复杂度：{{ COMPLEXITY_TEXT[String(t.complexity)] ?? t.complexity }}
          <span v-if="t.complexity_reason">（{{ t.complexity_reason }}）</span>
        </div>
        <div v-if="t.evidence_relevance" class="trace-line">
          证据相关性：{{ RELEVANCE_TEXT[String(t.evidence_relevance)] ?? t.evidence_relevance }}
          <span v-if="t.evidence_answerability">
            · 可答性：{{ ANSWERABILITY_TEXT[String(t.evidence_answerability)] ?? t.evidence_answerability }}
          </span>
          <span v-if="typeof t.evidence_confidence === 'number'">
            · 置信度 {{ Number(t.evidence_confidence).toFixed(2) }}
          </span>
        </div>
        <div v-if="t.evidence_reason" class="trace-line">
          评分依据：{{ t.evidence_reason }}
        </div>
        <div v-if="msg.verdict === 'no_knowledge'" class="trace-line trace-warn">
          结论：<strong>拒答</strong>——没有生成回答，直接说明知识库未找到相关内容
        </div>
        <div v-if="msg.verdict === 'clarify'" class="trace-line">
          结论：<strong>等待补充条件</strong>
          <span v-if="t.missing_information?.length"> · {{ t.missing_information.join('、') }}</span>
        </div>
        <div v-if="t.usage" class="trace-line">
          实际调用：模型 {{ t.usage.model_requests ?? 0 }} · 嵌入 {{ t.usage.embedding_requests ?? 0 }} · 重排 {{ t.usage.rerank_requests ?? 0 }} · 联网 {{ t.usage.web_requests ?? 0 }}
        </div>
        <div v-if="t.usage" class="trace-line">
          模型 Token：输入 {{ t.usage.model_input_tokens ?? '—' }} · 输出 {{ t.usage.model_output_tokens ?? '—' }}
          <span v-if="!t.usage.model_usage_complete">（部分用量未返回）</span>
          <span v-if="t.queue_wait_ms"> · 排队 {{ (t.queue_wait_ms / 1000).toFixed(2) }}s</span>
        </div>
      </div>
    </details>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { retrievalModeLabel } from '@/stores/chat';
import type { Message } from '@/types/chat';

const props = defineProps<{ msg: Message }>();

const t = computed(() => props.msg.ragTrace ?? {});

const steps = computed(() => props.msg.ragSteps ?? []);

const formatElapsed = (ms: number) => `${(ms / 1000).toFixed(1)}s`;

/*
  后端给的是枚举值（simple / weak / partial…），直接摆出来是一句黑话。
  这里只负责翻译，**判据不在这里**——"relevance=none 就拒答"那条规则
  在后端 `rag/grading.py::resolve_route`，是唯一权威。

  三张表都留了 `?? 原值` 兜底：后端将来加了新枚举值，界面会显示那个
  英文词，而不是显示 "undefined"。显示得难看比显示得错误好。
*/
const COMPLEXITY_TEXT: Record<string, string> = {
  simple: '简单（单份资料即可回答）',
  complex: '复杂（需跨多份资料综合）',
};

const RELEVANCE_TEXT: Record<string, string> = {
  none: '不相关',
  weak: '沾边',
  strong: '明确相关',
};

const ANSWERABILITY_TEXT: Record<string, string> = {
  none: '答不了',
  partial: '线索不足',
  sufficient: '足以支撑回答',
};


/**
 * 检索漏斗：召回 → 合并 → 精排输入 → 输出。
 * 任何一级缺数据就整条不显示——摆一条半截的漏斗比不摆更误导。
 */
const funnel = computed(() => {
  const tr = t.value;
  const recall = tr.recall_count;
  if (recall == null) return '';
  const merged = tr.post_merge_candidate_count ?? '—';
  const rerankIn = tr.rerank_candidate_count ?? '—';
  const out = tr.retrieved_chunks?.length ?? tr.retrieval_top_k ?? '—';
  return `检索漏斗：召回 ${recall} → 合并后 ${merged} → 精排输入 ${rerankIn} → 输出 top${out}`;
});
</script>

<style scoped>
/*
  重排降级 / 拒答结论那行要用警告色——它不是一条普通读数，是个异常。

  用 `--warning-text` 而不是 `--warning`：这套变量里 `--warning` 是**填充色**
  （看 `.chip-edge` 的用法，那是拿去做 color-mix 的边框）， `--warning-text`
  才是给 `color:` 用的、按背景校准过的那个。原先写的是 `--warning`，
  浅色主题下量出来只有 3.41:1（WCAG AA 要 4.5）——`scripts/audit-collapsed.mjs`
  抓到的。深色主题要亮、浅色主题要暗，一个色值盖不住两种底。
*/
.trace-warn { color: var(--warning-text); }
.trace-warn strong { font-weight: 700; }

/*
  判定理由那个括注**没有**单独的样式，是故意的。

  原先写了 `opacity: 0.75` 想让它弱一档，被 `scripts/audit-collapsed.mjs`
  量出来两套主题都不达标（浅色 3.08:1、深色 4.21:1，WCAG AA 要 4.5）——
  想弱化文字，而弱化就是对比度出问题的原因。这个底色下没有可用的中间档，
  所以干脆不弱化；中文括号「（）」本身已经够把它和正文分开了。

  （这条注释留着是因为"加个 opacity 显得次要"太顺手了，会有人再写一遍。）
*/
</style>
