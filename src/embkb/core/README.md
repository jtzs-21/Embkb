# 共享基础模块

提供会话、模型服务底层、索引绑定以及 CAN 计算等可复用能力。

## 文件

| 路径 | 用途 |
| --- | --- |
| [`__init__.py`](__init__.py) | 声明后端共享基础子包 |
| [`caching.py`](caching.py) | 用 SingleFlight 合并正在执行的相同请求 |
| [`can_timing.py`](can_timing.py) | 精确枚举 bxCAN 位时序并生成 CAN_BTR 编码 |
| [`concurrency.py`](concurrency.py) | 限制请求与模型并发并串行化同一会话 |
| [`embedding.py`](embedding.py) | 封装百炼向量接口，支持批量调用、重试和查询缓存 |
| [`exception_handlers.py`](exception_handlers.py) | 注册 FastAPI 全局异常处理并统一响应结构 |
| [`index_state.py`](index_state.py) | 绑定 Milvus 集合、SQLite 文件、模型指纹和版本锁 |
| [`memory.py`](memory.py) | 实现进程内和 Redis 会话读取、保存、裁剪与回放 |
| [`paths.py`](paths.py) | 统一定位项目根目录、数据区、上传暂存与前端产物 |
| [`provider_errors.py`](provider_errors.py) | 区分供应商瞬时错误、速率限制和持久配额错误 |
| [`reranker.py`](reranker.py) | 调用百炼重排，验证返回分数并复用缓存 |
| [`steps.py`](steps.py) | 为问答、Agent 和检索阶段构造统一的步骤帧 |
| [`stm32_registers.py`](stm32_registers.py) | 定义 bxCAN 寄存器地址、位域、复位值与来源版本 |
| [`telemetry.py`](telemetry.py) | 按请求记录模型调用次数、耗时和可用的 token 用量 |
| [`text.py`](text.py) | 用轻量规则识别可跳过检索的寒暄输入 |
