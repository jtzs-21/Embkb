# 工作台页面

提供文档管理、版本比较、历史会话、检索调试与 A/B 实验。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`DebugView.vue`](DebugView.vue) | 交互比较召回片段和分数，提供 A/B 实验入口 |
| [`DocumentImpact.vue`](DocumentImpact.vue) | 上传新旧资料版本，查看影响范围并对候选文件重测 |
| [`DocumentsView.vue`](DocumentsView.vue) | 管理文档上传、任务轮询、文档列表及变更分析入口 |
| [`HistoryView.vue`](HistoryView.vue) | 浏览和删除历史会话并回到原对话模式继续提问 |
| [`RagLab.vue`](RagLab.vue) | 选择标注题与策略，查看 A/B 证据、回答、时延并导出 |
