<template>
  <aside class="sidebar">
    <div class="sidebar-header">
      <div class="logo-icon" aria-hidden="true">
        <img :src="brandMark" class="brand-mark-image" alt="" />
      </div>
      <div class="brand-copy">
        <h1>知识库助手</h1>
        <span>Embedded KB</span>
      </div>
    </div>

    <div class="workspace-switcher">
      <span class="workspace-orb" aria-hidden="true"></span>
      <span class="workspace-copy">
        <strong>嵌入式知识空间</strong>
        <small>{{ workspaceMeta }}</small>
      </span>
    </div>

    <nav class="sidebar-nav" aria-label="主导航">
      <button
        v-for="item in NAV"
        :key="item.id"
        type="button"
        :class="['nav-btn', { active: chatStore.activeNav === item.id }]"
        :aria-label="item.label"
        @click="chatStore.activeNav = item.id"
      >
        <i :class="item.icon"></i>
        <span>{{ item.label }}</span>
      </button>
    </nav>

    <div class="sidebar-bottom">
      <div class="theme-control">
        <span class="theme-control-label">
          <i :class="theme === 'light' ? 'fa-regular fa-sun' : 'fa-regular fa-moon'"></i>
          <span>{{ theme === 'light' ? '浅色模式' : '深色模式' }}</span>
        </span>
        <ThemeToggle :theme="theme" @toggle="$emit('toggle-theme')" />
      </div>

      <div class="user-panel">
        <span class="user-avatar">{{ 'KB' }}</span>
        <span class="user-copy">
          <strong>本地知识库</strong>
          <small>{{ workspaceMeta }}</small>
        </span>
        <span class="user-actions">
          <!--
            新会话：翻篇保留（换 session id，旧会话留在历史页）。
            必须排在垃圾桶**前面**——main.css 的 `.user-actions button:last-child:hover`
            是垃圾桶专属的红色 hover，排后面会把红色抢过来。
            v-if 限定三条聊天路：非会话页 sessionKey() 会返回 'history' 这类值，
            点一下就在 localStorage 里造一个没人用的垃圾键（switchMode 注释里的坑）。
          -->
          <button
            v-if="CHAT_NAVS.includes(chatStore.activeNav)"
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
            @click="chatStore.handleClearChat()"
          >
            <i class="fa-regular fa-trash-can"></i>
          </button>
        </span>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
/**
 * 侧边栏。
 *
 * 标记结构和类名沿用 SuperMew 的（这样 main.css 里那套 sidebar 样式直接生效），
 * 只把里面依赖 auth / threads / capabilities 的部分换掉——
 * 我们的后端没有登录、没有 Thread 列表、没有能力注册表。
 *
 * 导航从「智能对话 / 历史对话 / 能力中心 / 模型中心 / Skill / 评估」
 * 换成我们的六个入口。他那六块里有四块的背后我们没有对应后端。
 *
 * 「历史记录」对应他的「历史对话」——**同一件事，这次是真接上了后端**：
 * 他那个按钮背后是 Thread 列表接口，我们这边是 `/api/chat/sessions`。
 */
import { computed, onMounted } from 'vue';
import ThemeToggle from '@/components/ThemeToggle.vue';
import { useChatStore, CHAT_NAVS, type NavKey } from '@/stores/chat';
import { useLibraryStore } from '@/stores/library';
import brandMark from '@/assets/images/brand.svg';

defineProps<{
  theme: 'dark' | 'light';
}>();

defineEmits<{
  (e: 'toggle-theme'): void;
}>();

const NAV: { id: NavKey; label: string; icon: string }[] = [
  { id: 'kb', label: '知识库问答', icon: 'fa-solid fa-book-open' },
  { id: 'chat', label: '对话', icon: 'fa-regular fa-message' },
  { id: 'agent', label: 'Agent', icon: 'fa-solid fa-diagram-project' },
  { id: 'history', label: '历史记录', icon: 'fa-solid fa-clock-rotate-left' },
  { id: 'debug', label: '检索调试', icon: 'fa-solid fa-magnifying-glass-chart' },
  { id: 'documents', label: '文档库', icon: 'fa-regular fa-file-lines' },
];

const chatStore = useChatStore();
const library = useLibraryStore();
const workspaceMeta = computed(() => library.summary);

onMounted(async () => {
  try {
    await library.refresh();
  } catch {
    // 后端/Milvus 没起时显示「未连接」即可，不打扰用户
  }
});
</script>
