"""Step-back 提示：把过于具体的问题抽象成「上位问题」，与原问题拼接后一起检索（拼接而非替换，具体术语仍是强信号；参考 SuperMew 的 step_back 分支，MIT License, Copyright (c) 2026 icey1287）。"""

from langchain_core.messages import HumanMessage, SystemMessage

from embkb.llm.client import chat_model, invoke_model

# few-shot 用「具体 → 抽象」一对例子把方向说清楚，否则模型会反过来往具体走。
STEPBACK_PROMPT = (
    "你是「上位问题生成器」。用户的问题可能过于具体"
    "（带着具体型号、寄存器名、代码变量、某一次的条件），"
    "导致检索时匹配不到讲解原理和机制的段落。\n"
    "【任务】把这个问题提升到更概括的概念、机制或原理层面，"
    "生成一个更上位的问题。\n"
    "【约束】\n"
    "1. 只输出这一个上位问题，不要解释，不要出现「上位问题」等字眼。\n"
    "2. 要保留问题所属的技术领域，不要抽象到没有信息量"
    "（「嵌入式中断怎么工作」可以，「计算机是怎么工作的」不行）。\n"
    "3. 不要回答问题本身。\n"
    "【示例】\n"
    "原问题：STM32F103 的 CAN_BTR 寄存器怎么配波特率？\n"
    "上位问题：CAN 总线的波特率是由哪些参数决定的？\n"
    "原问题：FreeRTOS 里 xTaskCreate 的第四个参数填多少？\n"
    "上位问题：RTOS 创建任务时需要指定哪些属性？\n"
)


async def generate_stepback_question(question: str) -> str:
    """把具体问题抽象成一个更概括的「上位问题」。"""
    messages = [
        SystemMessage(content=STEPBACK_PROMPT),
        HumanMessage(content=question),  # 问题放 Human，System 里的示例教会方向
    ]
    response = await invoke_model(chat_model, messages)
    return response.content.strip()


def combine_for_retrieval(question: str, stepback_question: str) -> str:
    """把原问题和上位问题拼接成一条检索查询（拼接而非替换，保留具体术语这个强信号）。"""
    return f"{question}\n\n{stepback_question}"
