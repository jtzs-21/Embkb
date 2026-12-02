r"""开发启动入口：.venv\Scripts\python.exe main.py；应用本体在 src/embkb/api.py，这里只负责启动。"""

import sys

import uvicorn

# Windows 控制台默认 GBK，UTF-8 中文日志会乱码——乱码的警告等于没有警告。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass  # 输出被重定向到不支持重设编码的目标时忽略，不影响启动

if __name__ == "__main__":
    uvicorn.run("embkb.api:app", host="127.0.0.1", port=8000, reload=True)
