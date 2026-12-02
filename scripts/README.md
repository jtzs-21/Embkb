# 维护脚本

用于离线检查文档和编辑语料。更新题集前先核对[评测材料](../evaluation/README.md)的当前格式。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`check_doc_quality.py`](check_doc_quality.py) | 离线检查文档正文密度、目录噪声和 API 清单占比 |
| [`insert_before_marker.py`](insert_before_marker.py) | 在知识文档指定标记前插入一段内容 |
| [`insert_kb_chapter.py`](insert_kb_chapter.py) | 在第一章前插入新章节并保留概念导引 |
| [`sync_eval_corpus.py`](sync_eval_corpus.py) | 保留旧题集的语料同步流程，脚本使用 v2 字段 |

当前题集以 [v6.0.0 评测材料](../evaluation/README.md) 为准。旧同步脚本的写入模式适用于当时的 v2 题集。
