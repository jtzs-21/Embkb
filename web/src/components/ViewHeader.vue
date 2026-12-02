<script setup lang="ts">
/**
 * 各视图共用的标头：标题 + 一句说明 + 该视图自己的操作。
 *
 * 原来的版本左边有一道「线路色」竖条——那是旧视觉语言里表示
 * 「你在哪条线上」的手法。新体系里当前位置由**侧边栏的选中项**表达，
 * 标头不需要再重复一遍，所以竖条去掉了。
 *
 * `color` 这个 prop 仍然接收，但不再使用：五个视图都在传它，
 * 为了一个纯装饰参数去改五个文件的调用点不划算。四个视图改完之后可以删。
 */
defineProps<{
  title: string
  color?: string
  hint: string
  stations?: number
}>()
</script>

<template>
  <header class="vh">
    <h1>{{ title }}</h1>
    <p class="hint">{{ hint }}</p>
    <span v-if="stations" class="chip chip-info stops">{{ stations }} 步</span>
    <div class="actions"><slot name="actions" /></div>
  </header>
</template>

<style scoped>
.vh {
  display: flex;
  align-items: baseline;
  gap: var(--sp-3);
  padding: var(--sp-5) var(--sp-6) var(--sp-3);
}
h1 {
  margin: 0;
  font-size: var(--font-title);
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}
.hint { margin: 0; color: var(--muted); font-size: var(--font-small); }
.stops { align-self: center; }
.actions { margin-left: auto; display: flex; align-items: center; gap: var(--sp-2); }

@media (max-width: 720px) {
  .vh { padding: var(--sp-3) var(--sp-4) var(--sp-2); flex-wrap: wrap; }
  .hint { display: none; }
}
</style>
