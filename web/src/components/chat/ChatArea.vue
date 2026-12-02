<template>
  <!--
    主区。结构照 SuperMew 的 ChatArea：头部（标题 + 状态行 + 操作）+
    消息流 + 底部输入，右边挂知识面板。

    去掉的三处都是我们没有后端的：
      · 命令面板按钮（能力注册表的入口）
      · 「Run 状态连接已中断，重新连接」那条提示（没有可重连的 durable run）

    「历史对话」那个按钮现在是**真的有了**——但它不在这个头部，而在侧栏
    （「历史记录」那一项）。放在那儿是因为它管的是**所有**会话，
    不属于当前这一条路。
  -->
  <div :class="['chat-workspace', { 'no-evidence': !chatStore.modeCopy.hasEvidence }]">
    <section class="chat-area">
      <header class="chat-header">
        <div class="header-info">
          <div class="header-title-line">
            <h1>{{ threadTitle }}</h1>
            <!--
              Agent 那一栏有两条后端，这枚标就地变成切换器；其余两栏各只有
              一条路，仍然只当标签用。放在这儿而不是别处，是因为这本来就是
              界面里**唯一说明「现在在哪条路上」**的东西——切换器搁在这里，
              用户点完立刻在同一处看到结果。

              只在「当前没有请求在跑」时可点：跑到一半换后端，这一条的上下文
              就对不上了（Dify 那边的会话记忆在它自己手里）。

              样式在 main.css 的 `.segmented` / `.segmented-opt`——「检索策略」
              那个控件也用同一套，同一个东西不该在两处各写一份 CSS。
            -->
            <span
              v-if="chatStore.activeNav === 'agent'"
              class="chip chip-pass segmented"
              role="group"
              aria-label="选择 Agent 后端"
            >
              <button
                v-for="opt in AGENT_BACKENDS"
                :key="opt.key"
                type="button"
                :class="['segmented-opt', { active: chatStore.agentBackend === opt.key }]"
                :disabled="chatStore.busy"
                :title="opt.hint"
                @click="chatStore.pickAgentBackend(opt.key)"
              >
                {{ opt.label }}
              </button>
            </span>
            <span v-else class="chip chip-pass">{{ chatStore.modeCopy.label }}</span>
          </div>
          <span class="header-status-line">
            <span class="status-dot"></span>
            <span>{{ generationStatus }}</span>
            <span>·</span>
            <span>{{ contextSyncLabel }}</span>
          </span>
        </div>
        <div class="chat-header-actions">
          <!-- 新会话：翻篇保留（换 id，旧会话留在历史页）；流式中禁用，防旧流 token 续进新空列表 -->
          <button
            type="button"
            title="新会话"
            aria-label="新会话"
            :disabled="chatStore.busy"
            @click="chatStore.handleNewChat()"
          >
            <i class="fa-solid fa-plus"></i>
          </button>
          <button
            type="button"
            title="清空当前对话"
            aria-label="清空当前对话"
            :disabled="chatStore.busy"
            @click="chatStore.handleClearChat()"
          >
            <i class="fa-regular fa-trash-can"></i>
          </button>
        </div>
      </header>

      <div class="chat-container" ref="chatContainerRef" @scroll.passive="updateFollowBottom">
        <WelcomeScreen v-if="chatStore.messages.length === 0" />

        <MessageItem
          v-for="(msg, index) in chatStore.messages"
          :key="messageKey(msg, index)"
          :msg="msg"
          :msg-index="index"
          :ref="
            (el) => {
              if (el) messageItemRefs[index] = el;
            }
          "
          @cite-click="scrollToChunk"
        />
      </div>

      <ChatInput />
    </section>

    <!-- 不做检索的那条路（对话）没有证据可放，整列收掉。
         留着的话那一栏的标题「Live evidence / 知识脉络」和空态正文互相打脸。

         **Agent 现在在这里**：它有一个 search_knowledge_base 工具，一直在查
         知识库，检索步骤和引用都会回填（`stores/chat.ts` 的 hasEvidence）。
         原先它被归进"不做检索"那一类是错的——它只是没把过程报出来。 -->
    <KnowledgeContextPanel
      v-if="chatStore.modeCopy.hasEvidence"
      @cite-click="scrollToChunk"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUpdate, onMounted, ref, watch } from 'vue';
import WelcomeScreen from './WelcomeScreen.vue';
import MessageItem from './MessageItem.vue';
import ChatInput from './ChatInput.vue';
import KnowledgeContextPanel from './KnowledgeContextPanel.vue';
import { useChatStore } from '@/stores/chat';
import type { Message } from '@/types/chat';

const chatStore = useChatStore();

/** Agent 视图的两个后端。文案比 store 里的 modeCopy.label 短——它要挤在切换器里 */
const AGENT_BACKENDS = [
  {
    key: 'local' as const,
    label: '本地 Agent',
    hint: '自研 Agent：自己决定调用本地知识库还是联网，检索步骤和引用都会回填',
  },
  {
    key: 'dify' as const,
    label: 'Dify 多智能体',
    hint: '走 Dify 平台编排的主管 + 专家 Agent（需要 Dify 在跑）',
  },
];

const chatContainerRef = ref<HTMLDivElement | null>(null);
const messageItemRefs = ref<any[]>([]);

const threadTitle = computed(() => {
  const first = chatStore.messages.find(m => m.isUser && m.text.trim());
  if (!first) return '新对话';
  const t = first.text.trim();
  return t.length > 28 ? t.slice(0, 28) + '…' : t;
});

const generationStatus = computed(() => {
  if (chatStore.busy) return '正在生成';
  return chatStore.modeCopy.idleStatus;
});

const contextSyncLabel = computed(() =>
  chatStore.messages.length ? '上下文已同步' : '等待提问',
);

const messageKey = (message: Message, index: number) => {
  if (message.id !== undefined) return `message-${message.id}`;
  return `local-${index}-${message.isUser ? 'user' : 'assistant'}`;
};

onBeforeUpdate(() => {
  messageItemRefs.value = [];
});

const scrollToBottom = () => {
  if (chatContainerRef.value) {
    chatContainerRef.value.scrollTop = chatContainerRef.value.scrollHeight;
  }
};

const scrollToChunk = async (msgIndex: number, chunkIndex: number) => {
  const msgItem = messageItemRefs.value[msgIndex];
  if (!msgItem) return;

  msgItem.openReferences();
  await nextTick();

  const chunkEl = document.getElementById('chunk-' + msgIndex + '-' + chunkIndex);
  if (chunkEl) {
    chunkEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    chunkEl.classList.add('highlight-chunk');
    window.setTimeout(() => chunkEl.classList.remove('highlight-chunk'), 2000);
  }
};

let followBottom = true;
const updateFollowBottom = () => {
  const el = chatContainerRef.value;
  if (el) followBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100;
};

watch(
  () => [chatStore.messages.length, chatStore.messages.at(-1)?.text.length, chatStore.messages.at(-1)?.ragSteps?.length],
  () => { if (followBottom) void nextTick(scrollToBottom); },
);

onMounted(scrollToBottom);
</script>

