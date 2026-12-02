"""项目路径定位：PROJECT_ROOT 等路径常量统一从这里取；无项目内依赖，可在任何地方安全导入。"""

from pathlib import Path
import os


def _find_project_root() -> Path:
    """从本文件所在目录逐级向上找第一个含 pyproject.toml 的目录；找不到则以当前工作目录为准。"""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").exists():
            return parent
    # 兜底：装在 site-packages 里、源码树不在旁边时，只能以当前工作目录为准
    return Path.cwd()


PROJECT_ROOT = _find_project_root()

DATA_DIR = Path(os.environ.get("EMBKB_DATA_DIR", str(PROJECT_ROOT / "data")))

# 上传文件暂存区：worker 是另一进程读不到请求内存，先落盘、入库后由 worker 删掉。
UPLOAD_STAGING_DIR = DATA_DIR / "upload_staging"

FRONTEND_DIST = PROJECT_ROOT / "web" / "dist"
