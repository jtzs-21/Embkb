"""后台 worker：独立进程，处理不适合塞在 HTTP 请求里的长任务；目前只有索引 worker（`python -m embkb.workers.indexing`）消费 `index_jobs` 表。"""
