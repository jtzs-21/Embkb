<template>
  <!--
    一条消息。结构照 SuperMew 的 MessageItem：
      AI：头像 + 作者行（名字 · 已引用 N 个来源）+ 正文 + 引用来源 + 检索详情
      用户：右侧气泡，无头像
    **不对称是有意的**——两边都套气泡会变成一堆方框，读长回答很累。

    去掉的两块都是我们没有后端的：
      · 技能徽章（没有 Skill 注册表）
      · 「任务执行记录」（没有 Run / Event Journal，那张时间线填不出来）
  -->
  <div
    :class="[
      'message',
      msg.isUser ? 'user-message' : 'bot-message',
      { 'message-error': msg.isError },
    ]"
  >
    <div v-if="!msg.isUser" class="message-avatar" aria-hidden="true">
      <img :src="brandMark" class="brand-mark-image" alt="" />
    </div>

    <div class="message-column">
      <div v-if="!msg.isUser" class="message-author">
        <span>{{ msg.isError ? '请求失败' : '知识库助手' }}</span>
        <small v-if="msg.ragTrace?.retrieved_chunks?.length">
          已引用 {{ msg.ragTrace.retrieved_chunks.length }} 个来源
        </small>
      </div>

      <!--
        报错必须和答案长得不一样。
        少了这一支，请求失败会被渲染成一条普通回答，读者分不清
        「模型说这题知识库里没有」和「这次请求根本没跑成」。
      -->
      <div v-if="msg.isError" class="message-error-body">
        <i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>
        <span>{{ msg.text }}</span>
      </div>

      <template v-else-if="msg.isUser">
        <MessageContent :text="msg.text" :is-user="true" :msg-index="msgIndex" />
      </template>

      <template v-else>
        <ThinkingTrace v-if="msg.isThinking && !msg.text" :msg="msg" :msg-index="msgIndex" />

        <template v-else>
          <MessageContent
            :text="msg.text"
            :is-user="false"
            :msg-index="msgIndex"
            @cite-click="onCiteClick"
          />
          <References
            ref="referencesRef"
            :msg="msg"
            :msg-index="msgIndex"
            @cite-click="onCiteClick"
          />
          <RetrievalTraceDetails :msg="msg" />
        </template>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import MessageContent from './MessageContent.vue';
import ThinkingTrace from './ThinkingTrace.vue';
import References from './References.vue';
import RetrievalTraceDetails from './RetrievalTraceDetails.vue';
import type { Message } from '@/types/chat';
import brandMark from '@/assets/images/brand.svg';

defineProps<{
  msg: Message;
  msgIndex: number;
}>();

const emit = defineEmits<{
  (e: 'cite-click', msgIndex: number, chunkIndex: number): void;
}>();

const referencesRef = ref<InstanceType<typeof References> | null>(null);

const openReferences = () => {
  referencesRef.value?.openDetails();
};

defineExpose({ openReferences });

const onCiteClick = (msgIndex: number, chunkIndex: number) => {
  emit('cite-click', msgIndex, chunkIndex);
};
</script>

<style scoped>
.message-error-body {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  border: 1px dashed var(--warning);
  border-radius: var(--radius-md, 10px);
  background: color-mix(in srgb, var(--warning) 8%, transparent);
  padding: 10px 12px;
  color: var(--text-soft);
  font-size: var(--font-caption, 13px);
  line-height: 1.6;
}
.message-error-body i {
  margin-top: 3px;
  flex: none;
  color: var(--warning);
}
</style>
