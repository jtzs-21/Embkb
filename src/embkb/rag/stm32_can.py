"""STM32F103C8T6 bxCAN 的版本化手册资料与窄范围检索。"""

import re
import unicodedata
from dataclasses import dataclass

from embkb.rag.stm32_chip import (
    CAN_SCOPE, CAN_PACK_VERSION, RM0008_REVISION, RM0008_URL, TTCM_NOTE,
    datasheet_hit, errata_hit, match_register_question, register_answer,
)


@dataclass(frozen=True)
class ManualPassage:
    section: str
    first_page: int
    last_page: int
    summary: str

    def hit(self) -> dict:
        return {
            "source": "ST RM0008",
            "source_revision": RM0008_REVISION,
            "source_section": self.section,
            "source_url": f"{RM0008_URL}#page={self.first_page}",
            "page_start": self.first_page,
            "page_end": self.last_page,
            "text": self.summary,
        }


PCLK1 = ManualPassage(
    "6.2 · 时钟树与 APB1", 77, 77,
    "STM32F103 所用的 APB1 域最高允许 36 MHz。位时序计算输入为 CAN 外设所在的 APB 时钟频率。",
)
PROTOCOL = ManualPassage(
    "22.1–22.2 · bxCAN 简介与特性", 542, 542,
    "bxCAN 支持经典 CAN 2.0A 和 2.0B，最高位速率为 1 Mbit/s。"
    "STM32F103 有 14 个可配置滤波器组和两个接收 FIFO。"
    "可使用标准帧和扩展帧，扩展标识符并不代表 CAN FD。",
)
TIMING = ManualPassage(
    "22.7.7 · 位时序", 558, 559,
    "标称位时间由固定为 1 tq 的 SYNC_SEG、BS1 和 BS2 组成。采样点在 BS1 结束时。"
    "BS1 可配为 1–16 tq，BS2 为 1–8 tq，SJW 为 1–4 tq。"
    "位速率 = CAN 外设 APB 时钟频率 / [(BRP 字段值 + 1) × (1 + BS1 + BS2)]。"
    "采样点比例 = (1 + BS1) / (1 + BS1 + BS2)。"
    "BS1 和 BS2 是实际 tq 数，CAN_BTR 中 TS1、TS2 分别编码为实际值减 1。",
)
BTR = ManualPassage(
    "22.9.2 · CAN_BTR", 571, 572,
    "CAN_BTR 偏移为 0x1C，复位值为 0x01230000。位 9:0 是 BRP，19:16 是 TS1，"
    "22:20 是 TS2，25:24 是 SJW。各字段编码值加 1 得到实际分频或 tq 数。"
    "位 30 LBKM 控制环回，位 31 SILM 控制静默。应在初始化模式配置 CAN_BTR。",
)
FILTER = ManualPassage(
    "22.7.4 · 标识符滤波", 552, 554,
    "滤波器支持标识符掩码模式和标识符列表模式。掩码模式逐位指定必须匹配和忽略的位，"
    "列表模式把原本存掩码的空间用于另一个待匹配标识符。"
    "32 位滤波可比较标准或扩展标识符以及 IDE、RTR；16 位可配置两组字段，"
    "只覆盖扩展标识符的部分位。",
)
FILTER_FIFO = ManualPassage(
    "22.9.4 · CAN_FFA1R、CAN_FA1R", 581, 581,
    "CAN_FFA1R 的 FFAx 位为 0 时匹配帧进入 FIFO0，为 1 时进入 FIFO1。"
    "CAN_FA1R 的 FACTx 位启用对应滤波器组。改滤波值前可停用该组或进入滤波器初始化模式。"
    "STM32F103 的滤波器组编号为 0–13。",
)
RECEPTION = ManualPassage(
    "22.7.3 · 接收处理", 551, 552,
    "帧须正确接收且通过标识符滤波，硬件才会将它存入接收 FIFO。"
    "FMP 表示待处理帧数。软件读输出邮箱后通过 RFOM 释放它。"
    "只有使能 CAN_IER 的对应 FMPIE 位，FIFO 消息挂起才会产生中断请求。",
)
LOOPBACK = ManualPassage(
    "22.5.2–22.5.3 · 环回与静默环回", 548, 548,
    "环回将 bxCAN 自己发出的帧送回内部接收路径，仍要求该帧通过滤波。"
    "环回忽略外部 CANRX 输入和 ACK 错误，因此通过环回不能验证外部总线或收发器。"
    "同时设置 LBKM 和 SILM 时，静默环回保持 CANTX 为隐性，内部仍可自测。",
)
NORMAL = ManualPassage(
    "22.4.1–22.4.2 · 初始化与正常模式", 546, 546,
    "请求正常模式时清 CAN_MCR.INRQ，等待 CAN_MSR.INAK 清零。控制器观察到 11 个连续隐性位后才开始参与总线。"
    "CAN_FMR.FINIT 为 1 时接收被停用。",
)

_MODEL = re.compile(r"(?<![a-z0-9])(?:stm32[ -]?[a-z]\d{1,3}[a-z0-9]*|[fghluw]\d{3}(?:[a-z][a-z0-9]+)?)")
_SUPPORTED_MODELS = {"f103", "f103c8", "f103c8t6"}
_CAN = re.compile(r"\b(?:bxcan|fdcan|can)\b|\bcan_", re.ASCII)
_OTHER_BUS = re.compile(r"串口|蓝牙|\b(?:usart\d*|uart\d*|modbus|i2c|spi|lin)\b", re.ASCII)
_FD = re.compile(r"(?<![a-z])(?:fd[ -]?can|can[ -]?fd)(?![a-z])|\bfd\s*帧", re.ASCII)
_TIMING = re.compile(r"波特率|位速率|位时序|采样点|预分频|分频|\b(?:brp|ts1|ts2|sjw|can_btr|pclk1|baud(?:rate)?)\b", re.ASCII)
_FILTER = re.compile(r"过滤|滤波|筛选|掩码|filter|\bcan_(?:fmr|f[ams]1r|ffa1r)\b", re.ASCII)
_NO_RX = re.compile(r"收不到|不收帧|接收不到|接收失败")
_RECEPTION = re.compile(r"接收中断|接收帧|收帧|回调|环回|回环|\b(?:fifo[01]?|fmp[01]?|rfom[01]?|can_rf[01]r|loopback)\b", re.ASCII)
_PROTOCOL = re.compile(r"经典\s*can|can\s*2\.0|帧格式|标准帧|扩展帧|支持.{0,8}can|多少.{0,8}滤波器")
_OBSERVATION = re.compile(r"[:：=]|\d|通过|没通过|正常模式|静默|不进|有波形|没波形|示波器|逻辑分析仪")
_FIFO_COUNT = re.compile(r"\b(?:fifo\s*([01])(?:\s*(?:的\s*)?fmp)?|fmp\s*([01]))\s*[:=是为]\s*([0-3])\b", re.ASCII)
_LOOPBACK_PASSED = re.compile(r"(?:环回|回环|loopback)\s*(?:测试\s*)?(?:通过|成功|正常)")


@dataclass(frozen=True)
class CanPlan:
    topic: str
    hits: list[dict]
    answer: str = ""
    verdict: str = "answer"
    version: str = CAN_PACK_VERSION


def _diagnose_fifo(query: str, readings: dict[str, str], top_k: int) -> CanPlan:
    readings_label = "、".join(f"FIFO{fifo} = {count}" for fifo, count in sorted(readings.items()))
    if any(count != "0" for count in readings.values()):
        checks = [(RECEPTION,
                   f"按你给出的读数（{readings_label}），已有帧进入接收 FIFO。"
                   "先在对应 FIFO 轮询读取输出邮箱，再写 RFOM 释放邮箱，并检查 CAN_IER 的对应 FMPIE 和中断处理")]
    else:
        checks = [
            (RECEPTION, f"按你给出的读数（{readings_label}），已测 FIFO 当前没有待处理帧。"
                        "FMP 是当前待处理数，单次读到 0 不能确定丢帧原因"),
            (NORMAL, "在已知对端持续发帧时，分别检查 CAN_MSR.INAK 和 CAN_FMR.FINIT 是否为 0，再重读两个 FIFO 的 FMP"),
            (FILTER_FIFO, "若仍为 0，核对相关滤波器组是否激活（CAN_FA1R.FACTx）以及帧被分配到哪个 FIFO（CAN_FFA1R.FFAx）"),
        ]
    if _LOOPBACK_PASSED.search(query):
        checks.insert(1, (LOOPBACK, "环回通过可验证内部收发路径和本次滤波匹配；环回绕过外部 CANRX，因此外部总线和收发器还需要实测"))
    selected = checks[:top_k]
    answer = "\n\n".join(f"{text}[{index}]。" for index, (_, text) in enumerate(selected, 1))
    return CanPlan("reception", [passage.hit() for passage, _ in selected], answer)


def can_plan(question: str, *, follow_up: bool = False, top_k: int = 5) -> CanPlan:
    query = unicodedata.normalize("NFKC", question).lower()
    models = {model.removeprefix("stm32").strip(" -") for model in _MODEL.findall(query)}
    if models - _SUPPORTED_MODELS:
        return CanPlan("other_device", [], "当前资料包适用于 STM32F103C8T6。你提到的型号需要查自己的参考手册，请切回全部知识库查询。", "no_knowledge")
    outside = CanPlan("outside_pack", [], "当前资料包覆盖 STM32F103C8T6 的 CAN 位时序、滤波、帧格式和收帧排查。这个问题没有可用证据，可切回全部知识库查询。", "no_knowledge")
    if _OTHER_BUS.search(query) and not _CAN.search(query):
        return outside

    register = match_register_question(query)
    if register:
        answer, hits = register_answer(*register, include_errata=top_k > 1)
        return CanPlan("register", hits, answer)
    if re.search(r"时间触发|ttcm|t(?:tc|cc)an|硬件时戳|硬件时间戳", query):
        return CanPlan("errata", [errata_hit()], f"{TTCM_NOTE[:-1]}[1]。")
    if re.search(r"rev_id|硅片修订", query):
        hit = errata_hit(identity=True)
        return CanPlan("chip", [hit], f"{hit['text']}[1]。")
    if re.search(r"flash.*(?:容量|多大)|(?:闪存|sram|内核).*(?:容量|多大|是什么|多少)", query):
        hit = datasheet_hit()
        return CanPlan("chip", [hit], f"{hit['text'][:-1]}[1]。")

    if _FD.search(query):
        response = "STM32F103C8T6 的 bxCAN 支持经典 CAN 2.0A/2.0B，不能配置成 CAN FD，也不支持 CAN FD 数据段速率切换[1]。"
        return CanPlan("can_fd", [PROTOCOL.hit()], response)

    readings = {fifo or field: count for fifo, field, count in _FIFO_COUNT.findall(query)}
    if readings:
        return _diagnose_fifo(query, readings, top_k)

    passages = []
    topics = []
    no_rx = _NO_RX.search(query)
    if no_rx or _RECEPTION.search(query) or (follow_up and _OBSERVATION.search(query)):
        if no_rx and not follow_up and not _OBSERVATION.search(_MODEL.sub("", query)):
            return CanPlan(
                "reception", [RECEPTION.hit()],
                "先读取实际配置的 FIFO 的 FMP。待处理数大于 0 表示已有帧通过接收和滤波，可以转查软件读取或接收中断[1]。"
                "你现在用正常模式还是环回模式？FIFO0、FIFO1 的 FMP 分别是多少？",
                "clarify",
            )
        passages.extend((RECEPTION, LOOPBACK, FILTER_FIFO, NORMAL))
        topics.append("reception")
    if _TIMING.search(query):
        passages.extend((TIMING, BTR))
        topics.append("timing")
    if _FILTER.search(query):
        passages.extend((FILTER, FILTER_FIFO, PROTOCOL))
        topics.append("filter")
    if _PROTOCOL.search(query):
        passages.append(PROTOCOL)
        topics.append("protocol")
    if not topics:
        return outside
    return CanPlan("+".join(topics), [passage.hit() for passage in dict.fromkeys(passages)])
