import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 构建产物交给 FastAPI 同源提供（src/embkb/api.py 挂载）。
// 开发时 dev server 把 /api 与 /health 代理到 uvicorn，
// 免得为了改一行样式就重跑一次后端。
export default defineConfig({
  plugins: [vue()],
  // `@/...` 别名。tsconfig 里也配了一份，两处必须一致
  // （tsconfig 管类型检查，这里管打包，漏一边就报找不到模块）。
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  // 构建产物挂在 FastAPI 的 /static 下（src/embkb/api.py 只挂这一个目录），
  // 所以资源引用要以 /static/ 开头——用默认的 / 会 404。
  base: '/static/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/health': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
