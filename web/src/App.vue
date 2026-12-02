<script setup lang="ts">
/**
 * 应用外壳。结构照 SuperMew 的 App.vue：
 *   .app-page（页面底 + 淡点纹理）→ .app-wrapper（大圆角容器）→ 侧栏 + 主区
 *
 * 他的主区按 activeNav 切七块：设置 / 模型中心 / 能力中心 / 评估 / 对话。
 * 我们**只保留对话那一块**——其余四块背后是他自己的后端（模型控制面、
 * 能力注册表、评估工作台），我们一个都没有，留着就是四个空壳。
 *
 * 他那两团飘在页底的光晕也没要：是紫调的，跟这套暖色对不上，
 * 去掉之后页底就剩 --page-bg 加一层淡点纹理。
 *
 * 我们多出来的是检索调试和文档库（他那儿对应 DocumentSettings，
 * 但形状差得远），这两块用我们自己的视图。
 */
import { defineAsyncComponent, onMounted, ref, watch } from 'vue'
import Sidebar from '@/components/Sidebar.vue'
import { useChatStore } from '@/stores/chat'

const ChatArea = defineAsyncComponent(() => import('@/components/chat/ChatArea.vue'))
const DebugView = defineAsyncComponent(() => import('@/components/views/DebugView.vue'))
const DocumentsView = defineAsyncComponent(() => import('@/components/views/DocumentsView.vue'))
const HistoryView = defineAsyncComponent(() => import('@/components/views/HistoryView.vue'))

const chatStore = useChatStore()

type Theme = 'light' | 'dark'
const storedTheme = localStorage.getItem('embkb-theme')
const theme = ref<Theme>(storedTheme === 'dark' ? 'dark' : 'light')

const applyTheme = (t: Theme) => {
  document.documentElement.dataset.theme = t
  document.documentElement.style.colorScheme = t
  localStorage.setItem('embkb-theme', t)
}
const toggleTheme = () => {
  theme.value = theme.value === 'light' ? 'dark' : 'light'
}
watch(theme, applyTheme, { immediate: true })

watch(
  () => chatStore.activeNav,
  (next, prev) => {
    chatStore.switchMode(prev, next)
    void chatStore.loadThread(next)
  },
)

onMounted(() => {
  void chatStore.loadThread()
})
</script>

<template>
  <div class="app-page">
    <div class="app-wrapper">
      <Sidebar :theme="theme" @toggle-theme="toggleTheme" />

      <main class="main-content">
        <DebugView v-if="chatStore.activeNav === 'debug'" />
        <DocumentsView v-else-if="chatStore.activeNav === 'documents'" />
        <HistoryView v-else-if="chatStore.activeNav === 'history'" />
        <ChatArea v-else />
      </main>
    </div>
  </div>
</template>
