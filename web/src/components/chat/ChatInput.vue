<template>
  <!--
    输入区。结构和类名沿用 SuperMew 的 ChatInput（input-area-wrapper /
    input-area / chat-input-textarea / send-btn），main.css 里那套样式直接生效。

    剥掉的全是他们有、我们没有的：
      · 模式选择器（能力注册表） · 「查看能力」入口 · 能力目录同步提示
      · 沙箱语言选择 · 技能快捷提示 · HITL 补充面板
    留下的是输入框本身、附件位（他们也是禁用的）、发送/停止按钮和底部提示。

    **加回来的一个**：知识库问答这一栏的「检索策略」单选（见下）。剥离时那条
    "模式选择器"指的是他们的能力注册表（SubAgent/技能那套），我们确实没有；
    而检索策略是我们真有的、真能切的，属于两回事。
  -->
  <div class="input-area-wrapper">
    <!--
      检索策略。**只在知识库问答那一栏出现**：另外两栏读不到这个开关——
      「对话」那条路根本不检索，「Agent」的检索是 Agent 工具内部调的，
      参数要穿透工具调用才带得进去（没做）。

      互斥单选，不是三个勾选框：后端 `rag/rag.py` 的 retrieve() 是
      `if hyde / elif stepback / elif transform`，同时开两个只会有一个生效、
      另一个被静默忽略——勾选框会让人以为两个都开了。

      跑着的时候不许换：这一轮已经带着旧策略发出去一半了，中途改值只会让
      界面上显示的策略和正在跑的那一轮对不上。
    -->
    <div v-if="chatStore.activeNav === 'kb'" class="kb-mode-row">
      <span
        class="chip chip-pass segmented"
        role="group"
        aria-label="选择知识范围"
      >
        <button
          v-for="scope in KB_SCOPES"
          :key="scope.key"
          type="button"
          :class="['segmented-opt', { active: chatStore.kbScope === scope.key }]"
          :aria-pressed="chatStore.kbScope === scope.key"
          :disabled="chatStore.busy"
          @click="chatStore.pickKbScope(scope.key)"
        >
          {{ scope.label }}
        </button>
      </span>
      <CanTimingTool v-if="chatStore.kbScope === 'stm32f103c8t6-can'" :can-discuss="!chatStore.isInputLocked" @discuss="fillCanQuestion" />
      <CanChipTool v-if="chatStore.kbScope === 'stm32f103c8t6-can'" />
      <CanDiagnosticTool v-if="chatStore.kbScope === 'stm32f103c8t6-can'" :can-discuss="!chatStore.isInputLocked" @discuss="fillCanQuestion" />
    </div>
    <div v-if="chatStore.activeNav === 'kb' && chatStore.kbScope === 'general'" class="kb-mode-row">
      <span
        class="chip chip-pass segmented"
        role="group"
        aria-label="选择检索策略"
      >
        <button
          v-for="opt in KB_MODES"
          :key="opt.key"
          type="button"
          :class="['segmented-opt', { active: chatStore.kbMode === opt.key }]"
          :disabled="chatStore.busy"
          :title="opt.hint"
          @click="chatStore.pickKbMode(opt.key)"
        >
          {{ opt.label }}
        </button>
      </span>
      <label class="chip">
        <input v-model="chatStore.kbAllowWeb" type="checkbox" :disabled="chatStore.busy" />
        允许联网补充
      </label>
      <!--
        **只在选了非默认策略时才出现这行字。**

        默认（混合检索）是评测里最稳的那条，这时候不需要解释什么，界面就是
        干净的；一旦切到另外三个——它们在本语料上实测不如默认——就必须当场
        说清楚，不然用户会以为"开了增强=效果更好"。数字见 README 的管线对比表。
      -->
      <span v-if="chatStore.kbMode !== 'hybrid'" class="kb-mode-caveat">
        <i class="fa-solid fa-circle-info" aria-hidden="true"></i>
        {{ activeModeHint }}
      </span>
    </div>

    <div class="input-area">
      <button
        class="attach-btn"
        type="button"
        title="当前版本暂不支持聊天附件"
        aria-label="聊天附件暂不可用"
        disabled
      >
        <i class="fa-solid fa-paperclip"></i>
      </button>

      <textarea
        ref="textareaRef"
        v-model="chatStore.userInput"
        class="chat-input-textarea"
        :placeholder="chatStore.activeNav === 'kb' && chatStore.kbScope !== 'general'
          ? '问位时序、滤波，或贴上收帧排查结果…'
          : chatStore.modeCopy.placeholder"
        :disabled="chatStore.isInputLocked"
        rows="1"
        @keydown="handleKeyDown"
        @compositionstart="handleCompositionStart"
        @compositionend="handleCompositionEnd"
        @input="autoResize"
      ></textarea>

      <button
        v-if="chatStore.isViewingStreamingThread"
        type="button"
        class="send-btn stop-btn"
        title="终止回答"
        aria-label="终止回答"
        @click="chatStore.handleStop()"
      >
        <i class="fa-solid fa-stop"></i>
      </button>

      <button
        v-else
        type="button"
        class="send-btn"
        :disabled="chatStore.isInputLocked || !chatStore.userInput.trim()"
        title="发送"
        aria-label="发送消息"
        @click="onSend"
      >
        <i class="fa-regular fa-paper-plane"></i>
      </button>
    </div>

    <div class="input-footer">
      <span>{{ chatStore.modeCopy.footerHint }}</span>
      <span><kbd>Enter</kbd> 发送 · <kbd>Shift</kbd> + <kbd>Enter</kbd> 换行</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue';
import CanTimingTool from './CanTimingTool.vue';
import CanChipTool from './CanChipTool.vue';
import CanDiagnosticTool from './CanDiagnosticTool.vue';
import { KB_MODES, useChatStore } from '@/stores/chat';

const chatStore = useChatStore();
const KB_SCOPES = [
  { key: 'general', label: '全部知识库' },
  { key: 'stm32f103c8t6-can', label: 'STM32F103C8T6 CAN' },
] as const;
const textareaRef = ref<HTMLTextAreaElement | null>(null);

const activeModeHint = computed(
  () => KB_MODES.find(m => m.key === chatStore.kbMode)?.hint ?? '',
);

/**
 * 中文输入法选词时按 Enter 是「确认候选」，不是发送。
 * isComposing 记着这个状态——少它的话，用拼音打字时选词会把
 * 半截问题发出去。
 */
const isComposing = ref(false);

const MAX_H = 140;

/**
 * 高度跟着内容长。
 *
 * 空的时候**不设内联高度**，交回 CSS 里的单行高度。
 * 原因：空 textarea 的 scrollHeight 会被 placeholder 的折行带偏，
 * 宽度越小报得越大——于是一个空输入框被撑成一整块。空就是空，不需要量。
 */
const autoResize = () => {
  const el = textareaRef.value;
  if (!el) return;
  if (!el.value) {
    el.style.height = '';
    return;
  }
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, MAX_H) + 'px';
};

const handleCompositionStart = () => {
  isComposing.value = true;
};
const handleCompositionEnd = () => {
  isComposing.value = false;
  nextTick(autoResize);
};

const onSend = async () => {
  if (chatStore.isInputLocked || !chatStore.userInput.trim()) return;
  await chatStore.handleSend();
  nextTick(autoResize);
};

function fillCanQuestion(question: string) {
  chatStore.userInput = question;
  void nextTick(() => {
    autoResize();
    textareaRef.value?.focus();
  });
}

const handleKeyDown = (event: KeyboardEvent) => {
  if (event.key !== 'Enter' || event.shiftKey || isComposing.value) return;
  event.preventDefault();
  void onSend();
};

onMounted(() => {
  window.addEventListener('resize', autoResize);
  textareaRef.value?.focus();
});
onUnmounted(() => window.removeEventListener('resize', autoResize));
</script>

<style scoped>
/*
  检索策略那一行。贴在输入框上沿——它管的就是"这框里的问题怎么被检索"，
  搁远了对不上号。

  分段控件本身的样式在 main.css 的 `.segmented` / `.segmented-opt`
  （和 Agent 后端切换器共用一套），这里只管这一行的排布。
*/
.kb-mode-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 7px;
}
.kb-mode-caveat {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  color: var(--muted);
  font-size: var(--font-caption);
  line-height: 1.5;
}
.kb-mode-caveat i {
  flex: none;
}
</style>
