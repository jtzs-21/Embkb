<template>
  <div class="message-content thinking-content">
    <div class="thinking-header">
      <div class="thinking-dots">
        <span class="tdot"></span>
        <span class="tdot"></span>
        <span class="tdot"></span>
      </div>
      <span v-if="!msg.ragSteps || !msg.ragSteps.length" class="thinking-text">正在思考中...</span>
      <span v-else class="thinking-text">{{ msg.ragSteps[msg.ragSteps.length - 1].label }}</span>
      <span class="thinking-elapsed">已等待 {{ elapsedSeconds }} 秒</span>
    </div>

    <div v-if="waitingHint" class="thinking-hint">{{ waitingHint }}</div>

    <!--
      步骤列表。他这儿还多一层「子问题分组」（复杂问题会被拆成 2-4 个子问题
      并行检索，每组建一个可折叠的分组）。我们没有子问题分解，所以只有平铺这一层——
      分组的样式留着没用，反而让人以为漏渲染了。
    -->
    <div v-if="msg.ragSteps && msg.ragSteps.length" class="thinking-trace-lines">
      <div v-for="(step, sIdx) in msg.ragSteps" :key="sIdx" class="thinking-trace-line">
        <!--
          图标是 **emoji，当文本渲染**，不是 Font Awesome 的 class。
          这一点很容易改错：写成 `<i :class="step.icon">` 的话，
          `class="🔍"` 是个合法的空元素——**不报错，只是整列图标消失**，
          而且因为 <i> 还占着位置，看上去像"间距没调好"。
        -->
        <span class="thinking-trace-icon">{{ step.icon || '▶' }}</span>
        <span class="thinking-trace-label">{{ step.label }}</span>
        <span v-if="step.detail" class="thinking-trace-detail">{{ step.detail }}</span>
        <!--
          耗时优先显示"这一步花了多久"（stage_elapsed_ms），没有才退回累计耗时。
          一步步看的时候想知道的是"刚才那一步卡了多久"，不是"一共过了多久"——
          累计时间每一步都在涨，看久了反而看不出是哪一步慢。
        -->
        <span
          v-if="step.stage_elapsed_ms != null || step.elapsed_ms != null"
          class="thinking-trace-time"
        >
          {{ formatElapsed(step.stage_elapsed_ms ?? step.elapsed_ms ?? 0) }}
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import type { Message } from '@/types/chat';

const props = defineProps<{
  msg: Message;
  msgIndex: number;
}>();

const elapsedSeconds = ref(0);
let timer: ReturnType<typeof setInterval> | null = null;

const updateElapsed = () => {
  const startedAt = props.msg.thinkingStartedAt || Date.now();
  elapsedSeconds.value = Math.max(Math.floor((Date.now() - startedAt) / 1000), 0);
};

const waitingHint = computed(() => {
  if (elapsedSeconds.value >= 15) {
    return '上游模型或检索服务响应较慢，你可以继续等待，也可以随时终止回答。';
  }
  if (elapsedSeconds.value >= 10) {
    return '仍在处理中，复杂问题的检索与证据评估可能需要更久。';
  }
  return '';
});

onMounted(() => {
  updateElapsed();
  timer = setInterval(updateElapsed, 1000);
});

onUnmounted(() => {
  if (timer) clearInterval(timer);
});

const formatElapsed = (elapsedMs: number) => `${(elapsedMs / 1000).toFixed(1)}s`;

</script>
