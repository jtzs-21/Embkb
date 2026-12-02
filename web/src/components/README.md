# Vue 组件

由聊天组件、业务页面和跨页面的导航与布局组件组成。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`chat/`](chat/README.md) | 处理消息输入、流式对话、知识证据展示和 STM32 CAN 工具交互。 |
| [`views/`](views/README.md) | 提供文档管理、版本比较、历史会话、检索调试与 A/B 实验。 |

## 文件

| 路径 | 用途 |
| --- | --- |
| [`Sidebar.vue`](Sidebar.vue) | 渲染工作台导航、连接状态和知识库概况 |
| [`ThemeToggle.vue`](ThemeToggle.vue) | 提供深色和浅色主题切换入口 |
| [`ViewHeader.vue`](ViewHeader.vue) | 复用列表页标题、说明和操作区域的布局 |
