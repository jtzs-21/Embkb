# 问答组件

处理消息输入、流式对话、知识证据展示和 STM32 CAN 工具交互。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`CanChipTool.vue`](CanChipTool.vue) | 展示芯片资料包并查询、解码 bxCAN 寄存器 |
| [`CanDiagnosticTool.vue`](CanDiagnosticTool.vue) | 收集初始化配置、日志和观测值并展示 CAN 排查步骤 |
| [`CanTimingTool.vue`](CanTimingTool.vue) | 提交位时序计算参数并展示候选、误差与寄存器编码 |
| [`ChatArea.vue`](ChatArea.vue) | 组装聊天工作区、输入组件、消息列表和证据面板 |
| [`ChatInput.vue`](ChatInput.vue) | 管理提问输入、检索模式、专题和 CAN 工具入口 |
| [`KnowledgeContextPanel.vue`](KnowledgeContextPanel.vue) | 显示当前回答的检索步骤、耗时和证据摘要 |
| [`MessageContent.vue`](MessageContent.vue) | 渲染消息 Markdown 并处理正文中的引用交互 |
| [`MessageItem.vue`](MessageItem.vue) | 展示单条消息、流式状态、错误与引用子组件 |
| [`References.vue`](References.vue) | 展示引用片段、手册版本及原文定位入口 |
| [`RetrievalTraceDetails.vue`](RetrievalTraceDetails.vue) | 展开召回、合并、重排、上下文预算和耗时详情 |
| [`ThinkingTrace.vue`](ThinkingTrace.vue) | 显示流式步骤时间线及当前进度 |
| [`WelcomeScreen.vue`](WelcomeScreen.vue) | 渲染无消息时的欢迎视图和可填入输入框的示例 |
