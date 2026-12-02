<script setup lang="ts">
import { ref } from 'vue';
import { diagnoseCan, type CanDiagnosis } from '@/utils/kb';

const emit = defineEmits<{ (e: 'discuss', question: string): void }>();
const props = defineProps<{ canDiscuss: boolean }>();
const STORAGE = 'embkb.can.rx-diagnosis.v1';
const dialog = ref<HTMLDialogElement>();
const input = ref('');
const error = ref('');
const busy = ref(false);
const result = ref<CanDiagnosis>();

try {
  const saved = localStorage.getItem(STORAGE);
  if (saved) result.value = JSON.parse(saved);
} catch {
  result.value = undefined;
}

async function analyze() {
  const text = input.value.trim();
  if (!text || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    result.value = await diagnoseCan(text, result.value?.observations);
    localStorage.setItem(STORAGE, JSON.stringify(result.value));
    input.value = '';
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '诊断失败';
  } finally {
    busy.value = false;
  }
}

function clear() {
  result.value = undefined;
  error.value = '';
  input.value = '';
  localStorage.removeItem(STORAGE);
}

function discuss() {
  if (!props.canDiscuss || !result.value) return;
  emit('discuss', [
    'STM32F103C8T6 CAN 收不到帧。以下是排查记录，请依据手册说明如何验证下一步。',
    ...result.value.confirmed.map(item => `实测：${item.label} = ${item.value}（${item.excerpt}）`),
    ...result.value.configured.map(item => `配置：${item.label} = ${item.value}（${item.excerpt}）`),
    ...result.value.next_steps.slice(0, 3).map(item => item.text),
  ].join('\n'));
  dialog.value?.close();
}
</script>

<template>
  <button type="button" class="diagnostic-trigger" aria-haspopup="dialog" title="CAN 收帧诊断" @click="dialog?.showModal()">
    <i class="fa-solid fa-stethoscope" aria-hidden="true"></i> 收帧诊断
  </button>
  <dialog ref="dialog" class="diagnostic-dialog" aria-labelledby="can-diagnostics-title">
    <header>
      <h2 id="can-diagnostics-title">CAN 收帧诊断</h2>
      <button type="button" aria-label="关闭收帧诊断" title="关闭" @click="dialog?.close()"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
    </header>
    <form @submit.prevent="analyze">
      <label>初始化代码、日志或实测读数
        <textarea v-model="input" rows="4" maxlength="12000" placeholder="CAN_RF0R = 0x0&#10;CAN_RF1R = 0x0&#10;环回通过" :disabled="busy"></textarea>
      </label>
      <div class="actions">
        <button v-if="result" type="button" :disabled="busy" @click="clear">新建排查</button>
        <button type="submit" class="primary" :disabled="busy || !input.trim()">{{ result ? '追加观测' : '开始诊断' }}</button>
      </div>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="result" class="diagnostic-result" aria-live="polite">
      <section>
        <h3>已确认的观测</h3>
        <p v-if="!result.confirmed.length" class="muted">等待实测数据</p>
        <dl v-else>
          <div v-for="item in result.confirmed" :key="item.label">
            <dt>{{ item.label }}</dt><dd>{{ item.value }}</dd>
            <small>{{ item.excerpt }}</small>
          </div>
        </dl>
        <details v-if="result.configured.length">
          <summary>初始化配置与目标</summary>
          <dl><div v-for="item in result.configured" :key="item.label">
            <dt>{{ item.label }}</dt><dd>{{ item.value }}</dd><small>{{ item.excerpt }}</small>
          </div></dl>
        </details>
      </section>
      <section v-if="result.candidates.length">
        <h3>候选原因与线索</h3>
        <ul class="diagnostic-candidates"><li v-for="item in result.candidates" :key="item.text">
          {{ item.text }}
          <a v-for="id in item.citations" :key="id" :href="result.citations[id - 1].source_url"
            target="_blank" rel="noopener noreferrer" :title="result.citations[id - 1].source_section">[{{ id }}]</a>
        </li></ul>
      </section>
      <section>
        <h3>下一步怎么测</h3>
        <ol class="diagnostic-steps"><li v-for="item in result.next_steps" :key="item.text">
          {{ item.text }}
          <a v-for="id in item.citations" :key="id" :href="result.citations[id - 1].source_url"
            target="_blank" rel="noopener noreferrer" :title="result.citations[id - 1].source_section">[{{ id }}]</a>
        </li></ol>
        <button type="button" :disabled="!canDiscuss" @click="discuss">带入问答</button>
      </section>
    </div>
  </dialog>
</template>

<style scoped>
button, textarea { font: inherit; font-size: 13px; color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 6px; padding: 6px 8px; }
button { cursor: pointer; }
textarea { width: 100%; resize: vertical; }
.diagnostic-dialog { position: fixed; inset: 0; margin: auto; padding: 16px; width: min(640px, calc(100% - 24px)); max-height: calc(100% - 24px); color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 8px; }
.diagnostic-dialog::backdrop { background: rgb(0 0 0 / 48%); }
header, .actions { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.actions { justify-content: flex-end; margin-top: 6px; }
h2, h3, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 18px; }
h3 { font-size: 14px; }
form { margin: 10px 0; }
label { display: grid; gap: 4px; font-size: 13px; }
.primary { color: white; background: #175f58; border-color: #175f58; }
.diagnostic-result section { border-top: 1px solid var(--line); margin-top: 9px; padding-top: 7px; }
dl { margin: 4px 0; }
dl > div { display: flex; flex-wrap: wrap; gap: 3px 8px; margin-bottom: 4px; }
dd, dt { margin: 0; font-size: 13px; }
small { color: var(--muted); overflow-wrap: anywhere; }
.muted { color: var(--muted); font-size: 12px; }
ol, ul { padding-left: 20px; margin: 5px 0 8px; font-size: 13px; }
li { margin: 3px 0; }
a { margin-left: 3px; color: var(--accent); }
</style>
