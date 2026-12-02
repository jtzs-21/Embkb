# 评测材料

当前评测以 `dataset.json` 为母集，通过题目 ID 对齐引文，并用语料清单校验源文件。运行结果在本地 `evaluation/results/`。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`corpus_manifest.json`](corpus_manifest.json) | 记录 24 篇语料的相对路径、字节数、哈希与集合指纹 |
| [`dataset.json`](dataset.json) | 保存版本化题目、预期行为、会话上下文与必需来源 |
| [`evidence.json`](evidence.json) | 按题目保存逐字引文与章节锚点，支撑证据核验 |
