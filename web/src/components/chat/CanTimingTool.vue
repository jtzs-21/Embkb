<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import {
  calculateCanTiming,
  type CanTimingCandidate, type CanTimingInput, type CanTimingResult,
} from '@/utils/kb';

const emit = defineEmits<{ (e: 'discuss', question: string): void }>();
const props = defineProps<{ canDiscuss: boolean }>();
const dialog = ref<HTMLDialogElement | null>(null);
const values = reactive({ clock: 36, bitrate: 500, sample: 87.5, sjw: 1, tolerance: 0 });
const result = ref<CanTimingResult>();
const calculatedInput = ref<CanTimingInput>();
const error = ref('');
const status = ref('');
const busy = ref(false);
const shown = computed(() => result.value?.candidates.length
  ? result.value.candidates : result.value?.closest ? [result.value.closest] : []);
const display = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 6 });

watch(values, () => {
  result.value = undefined;
  error.value = '';
  status.value = '';
});

function open() {
  if (dialog.value && !dialog.value.open) dialog.value.showModal();
}

async function calculate() {
  if (busy.value) return;
  const input: CanTimingInput = {
    pclk1_hz: Math.round(values.clock * 1_000_000),
    bitrate_hz: Math.round(values.bitrate * 1_000),
    sample_point_pct: values.sample,
    sjw: values.sjw,
    max_bitrate_error_ppm: values.tolerance,
  };
  busy.value = true;
  error.value = '';
  status.value = '';
  try {
    result.value = await calculateCanTiming(input);
    calculatedInput.value = input;
  } catch (reason) {
    result.value = undefined;
    error.value = reason instanceof Error ? reason.message : '位时序计算失败';
  } finally {
    busy.value = false;
  }
}

async function copyRegister(candidate: CanTimingCandidate) {
  try {
    await navigator.clipboard.writeText(candidate.can_btr);
    status.value = `已复制 ${candidate.can_btr}`;
  } catch {
    status.value = '复制失败，可以选中 CAN_BTR 的值手动复制';
  }
}

function discuss() {
  const input = calculatedInput.value;
  if (!props.canDiscuss || !input || !result.value?.candidates.length) return;
  const configurations = result.value.candidates.slice(0, 2).map((item, index) =>
    `方案 ${index + 1}：BRP 分频 ${item.prescaler}，BS1 ${item.bs1} tq，BS2 ${item.bs2} tq，` +
    `SJW ${item.sjw} tq，总 ${item.total_tq} tq，实际 ${item.bitrate_hz} bit/s，` +
    `采样点 ${item.sample_point_pct}%，CAN_BTR = ${item.can_btr}。`,
  );
  emit('discuss', [
    `STM32F103C8T6 的 CAN 位时序：PCLK1 = ${input.pclk1_hz} Hz，目标 ${input.bitrate_hz} bit/s、` +
      `采样点 ${input.sample_point_pct}%，允许波特率误差 ${input.max_bitrate_error_ppm} ppm。`,
    ...configurations,
    '这些值来自计算器。请依据手册解释方案的取舍，区分计算结果和仍需实测的条件。',
  ].join('\n'));
  dialog.value?.close();
}
</script>

<template>
  <button type="button" class="tool-trigger" title="CAN 位时序计算器" aria-haspopup="dialog" @click="open">
    <i class="fa-solid fa-calculator" aria-hidden="true"></i> 位时序
  </button>
  <dialog ref="dialog" class="timing-dialog" aria-labelledby="can-timing-title">
    <header class="timing-header">
      <h2 id="can-timing-title">CAN 位时序</h2>
      <button type="button" class="icon-button" aria-label="关闭位时序计算器" title="关闭" @click="dialog?.close()">
        <i class="fa-solid fa-xmark" aria-hidden="true"></i>
      </button>
    </header>

    <form @submit.prevent="calculate">
      <fieldset :disabled="busy">
        <label>PCLK1（MHz）
          <input v-model.number="values.clock" type="number" min="0.000001" max="36" step="0.000001" required />
        </label>
        <label>目标波特率（kbit/s）
          <input v-model.number="values.bitrate" type="number" min="0.001" max="1000" step="0.001" required />
        </label>
        <label>目标采样点（%）
          <input v-model.number="values.sample" type="number" min="0.01" max="99.99" step="0.01" required />
        </label>
        <label>SJW（tq）
          <input v-model.number="values.sjw" type="number" min="1" max="4" step="1" required />
        </label>
        <label>波特率容差（ppm）
          <input v-model.number="values.tolerance" type="number" min="0" max="100000" step="1" required />
        </label>
        <button class="calculate" type="submit">
          <i class="fa-solid fa-calculator" aria-hidden="true"></i> {{ busy ? '计算中…' : '计算' }}
        </button>
      </fieldset>
    </form>

    <p v-if="error" class="timing-error" role="alert">{{ error }}</p>
    <section v-if="result" class="timing-results" aria-label="计算结果">
      <div class="results-header">
        <h3 v-if="result.match_count">符合波特率容差的组合：{{ result.match_count }} 组</h3>
        <h3 v-else class="timing-error">没有满足容差的组合，以下最接近值超差</h3>
        <span v-if="result.match_count > shown.length" class="muted">显示前 {{ shown.length }} 组</span>
      </div>
      <ol class="timing-options">
        <li v-for="item in shown" :key="item.can_btr" class="timing-option">
          <div class="option-head">
            <strong>{{ display.format(item.bitrate_hz / 1000) }} kbit/s · {{ display.format(item.sample_point_pct) }}%</strong>
            <span class="register">
              <code>{{ item.can_btr }}</code>
              <button type="button" class="icon-button" title="复制 CAN_BTR" :aria-label="'复制 CAN_BTR ' + item.can_btr" @click="copyRegister(item)">
                <i class="fa-regular fa-copy" aria-hidden="true"></i>
              </button>
            </span>
          </div>
          <dl class="timing-fields">
            <div><dt>分频</dt><dd>{{ item.prescaler }}</dd></div>
            <div><dt>BS1</dt><dd>{{ item.bs1 }}</dd></div>
            <div><dt>BS2</dt><dd>{{ item.bs2 }}</dd></div>
            <div><dt>SJW</dt><dd>{{ item.sjw }}</dd></div>
            <div><dt>总 tq</dt><dd>{{ item.total_tq }}</dd></div>
          </dl>
          <p class="muted">波特率误差 {{ display.format(item.bitrate_error_ppm) }} ppm · 采样点偏差 {{ display.format(item.sample_error_pp) }} 百分点</p>
        </li>
      </ol>
      <div class="timing-sources" aria-label="手册依据">
        <a v-for="citation in result.citations" :key="citation.source_url ?? citation.source" :href="citation.source_url ?? undefined"
          target="_blank" rel="noopener noreferrer" :title="citation.source_revision ?? undefined">
          {{ citation.source_section }} · 第 {{ citation.page_start }} 页
        </a>
      </div>
      <p v-if="status" class="muted" role="status">{{ status }}</p>
      <button v-if="result.match_count" type="button" class="discussion" :disabled="!canDiscuss" @click="discuss">
        <i class="fa-regular fa-comment" aria-hidden="true"></i> 询问方案取舍
      </button>
    </section>
  </dialog>
</template>

<style scoped>
.tool-trigger, .icon-button, .discussion, .calculate {
  cursor: pointer; color: var(--text); background: var(--surface-strong); border: 1px solid var(--line-strong);
  border-radius: 6px; padding: 6px 9px; font: inherit; font-size: 13px;
}
.tool-trigger:hover, .icon-button:hover, .discussion:hover { border-color: var(--accent); }
.timing-dialog {
  position: fixed; inset: 0; margin: auto;
  width: min(620px, calc(100% - 24px)); max-height: calc(100% - 24px); padding: 17px;
  background: var(--surface-strong); color: var(--text); border: 1px solid var(--line-strong); border-radius: 8px;
}
.timing-dialog::backdrop { background: rgb(0 0 0 / 48%); }
.timing-header, .results-header, .option-head, .register {
  display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;
}
.timing-header { margin-bottom: 12px; }
h2, h3, p, fieldset, dl, dd { margin: 0; letter-spacing: 0; }
h2 { font-size: 19px; }
h3 { font-size: 14px; }
fieldset { padding: 0; border: 0; min-width: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: end; gap: 8px 10px; }
label { display: grid; gap: 4px; min-width: 0; font-size: 13px; }
input { width: 100%; padding: 6px; color: var(--text); background: var(--surface); border: 1px solid var(--line-strong); border-radius: 5px; font: inherit; }
.calculate { width: 100%; background: #175f58; border-color: #175f58; color: #fff; }
.timing-error { color: light-dark(#a83431, #ffaaa4); margin-top: 5px; }
.timing-results { margin-top: 15px; border-top: 1px solid var(--line); padding-top: 10px; }
.timing-options {
  list-style: none; padding: 0 5px 0 0; margin: 5px 0 10px;
  max-height: min(48dvh, 420px); overflow-y: auto; scrollbar-gutter: stable;
}
.timing-option { padding: 8px 0; border-bottom: 1px solid var(--line); }
.timing-fields { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 3px; margin: 5px 0; font-size: 12px; }
.timing-fields dt, .muted { color: var(--muted); font-size: 12px; }
.timing-fields dd, .register { font-variant-numeric: tabular-nums; }
.timing-sources { display: flex; flex-wrap: wrap; gap: 4px 11px; font-size: 12px; }
.timing-sources a { color: var(--text); text-decoration: underline; text-underline-offset: 2px; }
.discussion { margin-top: 8px; }
@media (max-width: 460px) {
  fieldset { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .timing-dialog { padding: 12px; }
}
</style>
