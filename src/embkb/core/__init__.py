"""core：零项目依赖的可复用底层（不 import embkb 业务代码、配置靠依赖注入，可原样拷走）。本文件刻意不做 re-export，避免 import 时拉进 fitz、openai 等无关第三方依赖。"""
