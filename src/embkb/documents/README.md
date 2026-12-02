# 文档解析与存储

负责把上传文件转换成可检索片段，维护文档、父块和索引任务记录。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明文档解析与入库子包 |
| [`document.py`](document.py) | 解析多格式文档，清洗脱敏、分层切块并附上页码 |
| [`document_store.py`](document_store.py) | 在 SQLite 保存文档元数据、父块和可租约认领的索引任务 |
| [`multimodal.py`](multimodal.py) | 将扫描 PDF 逐页渲染并调用视觉模型，支持页缓存 |
