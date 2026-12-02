<script setup lang="ts">
import { ref } from 'vue';
import { getCanChip, getCanRegister, type ChipCatalog, type ChipRegister } from '@/utils/kb';

const dialog = ref<HTMLDialogElement | null>(null);
const catalog = ref<ChipCatalog>();
const register = ref<ChipRegister>();
const selected = ref('CAN_BTR');
const rawValue = ref('');
const revision = ref('');
const busy = ref(false);
const error = ref('');

async function lookup() {
  if (busy.value) return;
  const raw = rawValue.value.trim();
  const parsed = raw ? Number(raw) : undefined;
  if (raw && (!/^(?:0x[0-9a-f]{1,8}|\d{1,10})$/i.test(raw) || parsed! > 0xffffffff)) {
    error.value = '输入 32 位十六进制或十进制寄存器值';
    return;
  }
  busy.value = true;
  error.value = '';
  try {
    register.value = await getCanRegister(selected.value, parsed);
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '寄存器查询失败';
  } finally {
    busy.value = false;
  }
}

async function open() {
  if (dialog.value && !dialog.value.open) dialog.value.showModal();
  if (!catalog.value) {
    busy.value = true;
    error.value = '';
    try {
      catalog.value = await getCanChip();
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : '资料包加载失败';
    } finally {
      busy.value = false;
    }
  }
  if (catalog.value && !register.value) await lookup();
}
</script>

<template>
  <button type="button" class="chip-tool-trigger" title="芯片资料与寄存器" aria-haspopup="dialog" @click="open">
    <i class="fa-solid fa-microchip" aria-hidden="true"></i> 芯片资料
  </button>
  <dialog ref="dialog" class="chip-dialog" aria-labelledby="can-chip-title">
    <header>
      <h2 id="can-chip-title">{{ catalog?.device ?? 'STM32F103C8T6' }} 芯片资料</h2>
      <button type="button" aria-label="关闭芯片资料" title="关闭" @click="dialog?.close()">
        <i class="fa-solid fa-xmark" aria-hidden="true"></i>
      </button>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="busy" class="muted" role="status">查询中…</p>
    <template v-if="catalog">
      <details>
        <summary>资料包 {{ catalog.version }} · 手册、勘误与 SVD</summary>
        <ul class="documents">
          <li v-for="doc in catalog.documents" :key="doc.kind">
            <a :href="doc.url" target="_blank" rel="noopener noreferrer">{{ doc.title }} · {{ doc.version }}</a>
            <small v-if="doc.member" class="muted">{{ doc.member }}</small>
          </li>
        </ul>
        <label>硅片修订版（REV_ID）
          <select v-model="revision">
            <option value="">请选择读数</option>
            <option v-for="(_, id) in catalog.silicon_revisions" :key="id" :value="id">{{ id }}</option>
          </select>
        </label>
        <output v-if="revision" class="muted">{{ catalog.silicon_revisions[revision] }} · ES096 表 2</output>
      </details>
      <form @submit.prevent="lookup">
        <label>寄存器
          <select v-model="selected" :disabled="busy" @change="rawValue = ''; lookup()">
            <option v-for="item in catalog.registers" :key="item">{{ item }}</option>
          </select>
        </label>
        <label>实测值（选填）
          <input v-model="rawValue" placeholder="0x00050008" maxlength="10" :disabled="busy" />
        </label>
        <button type="submit" :disabled="busy">查询</button>
      </form>
      <section v-if="register" aria-label="寄存器详情">
        <h3>{{ register.name }}</h3>
        <dl class="register-meta">
          <div><dt>地址</dt><dd><code>{{ register.address }}</code></dd></div>
          <div><dt>偏移</dt><dd><code>{{ register.offset }}</code></dd></div>
          <div><dt>手册复位值</dt><dd><code>{{ register.reset }}</code></dd></div>
        </dl>
        <table>
          <thead><tr><th>位域</th><th>位位置</th><th>复位</th><th>实测解码</th></tr></thead>
          <tbody><tr v-for="field in register.fields" :key="field.name">
            <td><code>{{ field.name }}</code></td>
            <td>{{ field.width === 1 ? field.bit : `${field.bit + field.width - 1}:${field.bit}` }}</td>
            <td>{{ field.reset }}</td><td>{{ field.value ?? '—' }}</td>
          </tr></tbody>
        </table>
        <p class="muted">地址与位域来自 SVD。复位值以 RM0008 为准。</p>
        <a :href="register.source.source_url" target="_blank" rel="noopener noreferrer">
          {{ register.source.source_revision }} · 第 {{ register.source.page_start }} 页
        </a>
        <p v-if="register.errata">{{ register.errata.text }}
          <a :href="register.errata.source_url" target="_blank" rel="noopener noreferrer">ES096 · 第 23 页</a>
        </p>
      </section>
    </template>
  </dialog>
</template>

<style scoped>
button, input, select { font: inherit; font-size: 13px; color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 6px; padding: 6px 8px; }
button { cursor: pointer; }
.chip-dialog { position: fixed; inset: 0; margin: auto; padding: 16px; width: min(580px, calc(100% - 24px)); max-height: calc(100% - 24px); color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong); border-radius: 8px; }
.chip-dialog::backdrop { background: rgb(0 0 0 / 48%); }
header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
h2 { font-size: 18px; margin: 0; letter-spacing: 0; }
h3, p { margin: 8px 0 3px; }
summary { cursor: pointer; }
details { margin: 10px 0; }
.documents { margin: 6px 0; padding-left: 21px; overflow-wrap: anywhere; }
.documents small { display: block; }
form, .register-meta { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 8px; align-items: end; }
label { display: grid; gap: 3px; font-size: 13px; min-width: 0; }
input, select { width: 100%; }
dd, dt { margin: 0; font-size: 13px; }
dt, .muted { color: var(--muted); font-size: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--line); text-align: left; padding: 4px; }
a { color: var(--text); text-decoration: underline; }
</style>
