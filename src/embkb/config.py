from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

from embkb.core.paths import PROJECT_ROOT

ENV_FILE = PROJECT_ROOT / ".env"

# 第三方库也需要从 os.environ 读取凭据。
load_dotenv(ENV_FILE)


class Settings(BaseSettings):
    """全局配置类：自动从 .env 文件读取，环境变量映射到同名字段（不区分大小写）。"""

    deepseek_api_key: str                      # 必填：.env 里没有会启动时报错
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"

    app_name: str = "AI助手"  # 可选：.env 里没有会使用默认值
    rag_timeout_seconds: float = 180
    max_concurrent_rag_requests: int = Field(default=4,ge=1,le=64)
    max_concurrent_model_requests: int = Field(default=6,ge=1,le=64)
    rag_queue_timeout_seconds: float = Field(default=15,gt=0,le=120)
    model_queue_timeout_seconds: float = Field(default=30,gt=0,le=120)
    milvus_url: str = "http://localhost:19530"
    milvus_database: str = "Embkb"
    milvus_collection: str = "documents"
    embedding_dimension: int = 1024
    milvus_page_metadata: bool = False
    index_generation: str = "legacy"

    autostart_worker: bool = True

    embedding_api_key: str
    embedding_base_url: str
    embedding_model: str = "text-embedding-v4"

    rerank_model: str = "qwen3-vl-rerank"

    # Redis 数据库编号和键前缀为会话提供独立命名空间。
    redis_url: str = "redis://localhost:6379/3"
    redis_session_prefix: str = "embkb:session:"
    # 过期时间按会话最后一次活动计算。
    redis_session_ttl_days: int = 7
    session_memory_backend: str = "auto"

    tool_api_key: str | None = None

    mimo_api_key: str | None = None
    mimo_base_url: str = "https://api.xiaomimimo.com/v1"
    mimo_model: str = "mimo-v2.6-flash"
    mimo_max_pages: int = 200
    mimo_max_output_tokens: int = Field(default=4096,ge=512,le=16384)

    dify_base_url: str = "http://localhost/v1"
    dify_api_key: str | None = None

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,        # 指定从哪个文件读（绝对路径，不随 cwd 变）
        env_file_encoding="utf-8",
        extra="ignore",           # 忽略 .env 里没声明的变量（如以后的 TAVILY_KEY）
    )


settings = Settings()

# 配置和SQLite使用同一份启动时快照；切换后新进程使用新版本，现有请求继续使用旧版本。
from embkb.core.index_state import active_binding, embedding_profile

_binding = active_binding()
if _binding.collection:
    if _binding.database != settings.milvus_database:
        raise ValueError("活动索引数据库与配置不一致")
    if _binding.embedding_profile != embedding_profile(settings.embedding_model,settings.embedding_dimension,settings.embedding_base_url):
        raise ValueError("活动索引的嵌入模型或服务与配置不一致，请重建索引后切换")
    settings.milvus_collection = _binding.collection
    settings.index_generation = _binding.generation
    settings.milvus_page_metadata = _binding.schema_version >= 2
