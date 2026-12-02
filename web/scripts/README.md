# 前端检查脚本

包含 SSE 协议测试、浏览器界面校验、布局测量和截图脚本。浏览器检查通常需要已运行的后端和前端。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`audit-collapsed.mjs`](audit-collapsed.mjs) | 检查折叠状态下的聊天工作台与侧栏布局 |
| [`audit-contrast.mjs`](audit-contrast.mjs) | 采集主题样式并测量界面配色对比度 |
| [`measure.mjs`](measure.mjs) | 测量页面尺寸、定位元素与滚动区域 |
| [`peek.mjs`](peek.mjs) | 连接运行中的工作台并查看页面结构与状态 |
| [`shoot.mjs`](shoot.mjs) | 通过浏览器控制生成工作台截图 |
| [`test-stream.mjs`](test-stream.mjs) | 测试 UTF-8 分片、SSE 终态、取消和上传批量轮询 |
| [`verify-agent-switch.mjs`](verify-agent-switch.mjs) | 核对本地 Agent 与 Dify 切换和独立会话 |
| [`verify-agent.mjs`](verify-agent.mjs) | 验证 Agent 步骤、输出以及知识库引用展示 |
| [`verify-answer.mjs`](verify-answer.mjs) | 验证知识库问答的回答渲染及引用交互 |
| [`verify-history.mjs`](verify-history.mjs) | 验证会话恢复、新会话、持久化和历史列表 |
| [`verify-refusal.mjs`](verify-refusal.mjs) | 检查证据不足时的拒答文案、步骤与引用区域 |
| [`verify-upload.mjs`](verify-upload.mjs) | 验证文件上传、处理状态及文档列表是否更新 |
