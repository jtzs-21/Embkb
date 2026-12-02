"""Query 转换：把口语化问题改写成检索友好的关键词查询（去掉口语词/虚词，提炼技术术语）。"""

from langchain_core.messages import HumanMessage, SystemMessage

from embkb.llm.client import chat_model, invoke_model

QUERY_REWRITE_PROMPT = (
    "你是「检索查询优化器」，把自然语言问题改写成利于文档检索的关键词查询。\n"
    "【任务】提取核心名词、专有名词、技术术语，去掉口语词、虚词、人称代词。\n"
    "【输出】只输出改写后的查询文本，不要任何解释、引号或前缀。\n"
    "【示例】\n"
    "问题：那个STM32的串口该怎么配置啊？\n"
    "查询：STM32 UART 配置\n"
    "问题：他做的平衡车用的什么PID算法\n"
    "查询：平衡车 PID 算法\n"
)


async def transform_query(question: str) -> str:
    """把用户问题改写为检索用关键词查询。"""
    messages = [
        SystemMessage(content=QUERY_REWRITE_PROMPT),
        HumanMessage(content=question),  # 问题放 Human，System 里的示例教会格式
    ]
    response = await invoke_model(chat_model, messages)
    return response.content.strip()
