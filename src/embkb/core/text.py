"""问答输入的轻量规则。"""

_SMALLTALK = {"你好", "您好", "谢谢", "多谢", "再见", "拜拜", "你是谁", "在吗", "早上好"}


def is_smalltalk(question: str) -> bool:
    """只把独立寒暄及其标点变体判为闲聊。"""
    return question.strip().rstrip("!！?？。.,，~～ ") in _SMALLTALK
