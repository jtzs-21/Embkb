import { defineStore } from 'pinia'
import { ragCount, ragDocuments } from '@/utils/kb'

export const useLibraryStore = defineStore('library', {
  state: () => ({ documents: null as number | null, chunks: null as number | null }),
  getters: {
    summary: state => state.chunks === null ? '未连接' : `${state.documents ?? '—'} 份文档 · ${state.chunks.toLocaleString('zh-CN')} 个片段`,
  },
  actions: {
    update(documents: number, chunks: number) {
      this.documents = documents
      this.chunks = chunks
    },
    async refresh() {
      const [documents, chunks] = await Promise.all([ragDocuments(), ragCount()])
      this.update(documents.total, chunks.chunk_count)
    },
  },
})
