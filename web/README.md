# Vue 工作台

包含 Vue 应用、Vite 构建配置、图标和界面检查工具。开发预览通过 Vite 代理本地后端。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`public/`](public) | Vite 将此目录中的文件复制到构建输出。 |
| [`scripts/`](scripts/README.md) | 包含 SSE 协议测试、浏览器界面校验、布局测量和截图脚本。 |
| [`src/`](src/README.md) | 按页面组件、状态、网络接口和静态资源组织 Vue 工作台。 |

## 文件

| 路径 | 用途 |
| --- | --- |
| [`.npmrc`](.npmrc) | 指定前端安装所用的 npm registry |
| [`LICENSE-SuperMew.txt`](LICENSE-SuperMew.txt) | 保存引用自 SuperMew 的 MIT 许可与版权声明 |
| [`index.html`](index.html) | 定义 Vite HTML 入口、页面元信息、挂载点和首次渲染样式 |
| [`package-lock.json`](package-lock.json) | 锁定 npm 依赖树及下载完整性校验值 |
| [`package.json`](package.json) | 声明 Vue 工程依赖与开发、构建、检查命令 |
| [`tsconfig.json`](tsconfig.json) | 设置 TypeScript 检查规则、源码包含范围和路径别名 |
| [`vite.config.ts`](vite.config.ts) | 配置 Vue 插件、静态资源发布路径及开发代理 |

## 公开静态资源

| 路径 | 用途 |
| --- | --- |
| [`favicon.svg`](public/favicon.svg) | 提供浏览器标签页使用的站点图标 |
