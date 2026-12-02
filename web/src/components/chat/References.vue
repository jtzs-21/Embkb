<template>
  <!--
    拒答时不显示引用区。后端这时已经把 citations 清空了，所以这里其实也渲染
    不出来——但**两条路都堵上**是有意的：后端哪天决定"拒答也保留引用"
    （比如想让人看到"我检索到了这些但判了不够"），前端不会突然冒出
    一个跟"未找到相关内容"并排的引用列表。
  -->
  <div
    v-if="
      msg.verdict !== 'no_knowledge' &&
      msg.ragTrace &&
      msg.ragTrace.retrieved_chunks &&
      msg.ragTrace.retrieved_chunks.length
    "
    class="references-section"
  >
    <details ref="detailsRef" class="references-details">
      <summary class="references-title">
        <span><i class="fa-regular fa-bookmark"></i> 引用来源</span>
        <small>{{ msg.ragTrace.retrieved_chunks.length }} 个证据片段</small>
      </summary>
      <ul class="sources-list references-list">
        <li
          v-for="(chunk, cIdx) in msg.ragTrace.retrieved_chunks"
          :id="'chunk-' + msgIndex + '-' + (chunk.citation_id ?? cIdx + 1)"
          :key="cIdx"
          class="source-item"
        >
          <button
            type="button"
            class="ref-index cite-ref"
            :data-msg-index="msgIndex"
            :data-chunk-index="chunk.citation_id ?? cIdx + 1"
            @click="onCiteClick(chunk.citation_id ?? cIdx + 1)"
          >
            {{ chunk.citation_id ?? cIdx + 1 }}
          </button>
          <div class="source-content">
            <div class="source-title-line">
              <span class="source-file"
                ><i class="fa-regular fa-file-lines"></i>{{ chunk.filename }}</span
              >
            </div>
            <div class="source-meta-line">
              <!--
                显示的是**重排后的展示名次**，不是 RRF 名次。
                原先这里写「RRF #N」但值其实是列表下标——RRF 的排序发生在
                _hybrid_recall 内部，后端根本没把这个名次传出来。
                与其标一个对不上的名字，不如标它真实是什么。
              -->
              <template v-if="chunk.source_section">
                <span>{{ chunk.source_revision }}</span>
                <span>{{ chunk.source_section }}</span>
              </template>
              <span v-else>重排后 #{{ cIdx + 1 }}</span>
              <span v-if="chunk.rerank_score !== null && chunk.rerank_score !== undefined">
                Rerank {{ Number(chunk.rerank_score).toFixed(4) }}
              </span>
              <span v-else-if="!chunk.source_section">Rerank —</span>
              <span
                v-if="chunk.merged"
                class="chip chip-info"
                title="这一条是合并出来的：同一父块下的多个叶块并成了一个"
              >
                <i class="fa-solid fa-layer-group" aria-hidden="true"></i>
                并 {{ chunk.merged_child_count ?? 0 }}
              </span>
              <span v-if="chunk.text_length">{{ chunk.text_length }} 字</span>
              <span v-if="chunk.page_start">
                物理第 {{ chunk.page_start }}<template v-if="chunk.page_end && chunk.page_end > chunk.page_start">–{{ chunk.page_end }}</template> 页
              </span>
            </div>
            <a
              v-if="chunk.source_url?.startsWith('https://')"
              class="excerpt-toggle"
              :href="chunk.source_url"
              target="_blank"
              rel="noopener noreferrer"
            >
              <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i>
              打开手册原页
            </a>
            <div v-if="excerptOf(chunk, cIdx)" class="source-excerpt">
              <strong v-if="chunk.source_section">手册要点：</strong>
              <span>{{ excerptOf(chunk, cIdx) }}</span>
              <button
                v-if="isTruncatable(chunk)"
                type="button"
                class="excerpt-toggle"
                @click="toggleFull(cIdx)"
              >
                {{ expanded.has(cIdx) ? '收起' : '展开全文' }}
              </button>
            </div>
          </div>
        </li>
      </ul>
    </details>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import type { Message, RetrievedChunk } from '@/types/chat';

const props = defineProps<{
  msg: Message;
  msgIndex: number;
}>();

const emit = defineEmits<{
  (e: 'cite-click', msgIndex: number, chunkIndex: number): void;
}>();

const detailsRef = ref<HTMLDetailsElement | null>(null);

const openDetails = () => {
  if (detailsRef.value) detailsRef.value.open = true;
};

defineExpose({ openDetails });

const onCiteClick = (chunkIndex: number) => {
  emit('cite-click', props.msgIndex, chunkIndex);
};

/**
 * 片段预览：默认给后端截好的 snippet（240 字），点「展开全文」给完整原文。
 *
 * 合并出来的父块能到 1600~2400 字，五条全摊开会把回答淹掉；
 * 但截断后**必须留下展开的路**——只给开头还标着「引用片段」，
 * 比截断更糟的是它看上去像完整的。
 */
const expanded = ref(new Set<number>());

const excerptOf = (chunk: RetrievedChunk, idx: number) =>
  expanded.value.has(idx) ? chunk.text : chunk.snippet || chunk.text;

/**
 * 展开之后有没有东西可看——只剩几个字就不摆按钮了。
 *
 * 判据不是「全文比预览长」，是「长出来的部分值不值得点一下」：
 * 短句子一截正好卡在 240 附近时（实测有 249 字/240 字的），
 * 按钮点开只多 9 个字，看上去像坏了。多出来的部分够一行才算数。
 */
const EXTRA_CHARS_MIN = 60;

const isTruncatable = (chunk: RetrievedChunk) =>
  (chunk.text?.length ?? 0) - (chunk.snippet?.length ?? 0) >= EXTRA_CHARS_MIN;

const toggleFull = (idx: number) => {
  const next = new Set(expanded.value);
  if (next.has(idx)) next.delete(idx);
  else next.add(idx);
  expanded.value = next;
};
</script>
