"""HyDE 假设文档嵌入：检索前让 LLM 生成一段假设答案并拿它向量化检索（文档语言的向量离真实文档更近，提升命中质量）。"""

from langchain_core.messages import HumanMessage, SystemMessage

from embkb.llm.client import chat_model, invoke_model

HYDE_PROMPT = (
    "你是「假设文档生成器」。根据用户问题，写一段「假设出现在技术文档中」的回答。\n"
    "【风格】用文档的语言：具体、术语密集、陈述句，像手册或资料里的段落。\n"
    "【输出】只输出这段假设内容，不要解释，不要出现「假设」「如下」等词。\n"
    "【示例】\n"
    "问题：STM32 的 GPIO 怎么配成输出？\n"
    "假设文档：GPIO 端口配置为输出模式时，需设置 CRL/CRH 寄存器对应位为通用推挽输出，"
    "并配置输出速度；推挽输出可驱动负载或 LED。\n"
)


async def generate_hypothetical_document(question: str) -> str:
    """生成一段「假设文档」风格的回答。"""
    messages = [
        SystemMessage(content=HYDE_PROMPT),
        HumanMessage(content=question),  # 问题放 Human，System 里的示例教会文档风格
    ]
    response = await invoke_model(chat_model, messages)
    return response.content.strip()
