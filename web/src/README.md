# 前端源码

按页面组件、状态、网络接口和静态资源组织 Vue 工作台。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`assets/`](assets/README.md) | 存放会随 Vite 构建打包的图像和界面样式。 |
| [`components/`](components/README.md) | 由聊天组件、业务页面和跨页面的导航与布局组件组成。 |
| [`stores/`](stores/README.md) | 管理对话、路由模式、会话恢复、文档计数和连接状态。 |
| [`types/`](types/README.md) | 定义供 API 层、状态层和展示组件共享的数据结构。 |
| [`utils/`](utils/README.md) | 封装服务通信、流式事件处理、会话 ID 与安全文本渲染。 |

## 文件

| 路径 | 用途 |
| --- | --- |
| [`App.vue`](App.vue) | 组装侧栏和主界面，管理主题、页面切换与会话恢复 |
| [`main.ts`](main.ts) | 安装 Pinia、加载全局样式并挂载 Vue 应用 |
| [`vite-env.d.ts`](vite-env.d.ts) | 声明 Vite 客户端和构建期类型环境 |
