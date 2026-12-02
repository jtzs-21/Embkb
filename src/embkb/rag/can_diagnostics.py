"""Evidence-backed, read-only bxCAN receive diagnostics."""

import re
import unicodedata
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, Field

from embkb.core.stm32_registers import get_register
from embkb.rag.stm32_can import BTR, FILTER_FIFO, LOOPBACK, NORMAL, PCLK1, RECEPTION, TIMING
from embkb.rag.stm32_chip import register_hit

ObservationKey = Literal[
    "fifo0", "fifo1", "inak", "slak", "finit", "boff", "lec", "fmpie0", "fmpie1",
    "loopback", "bus_tx", "btr", "pclk1", "target_bitrate", "prescaler", "bs1", "bs2", "sjw",
]

LABELS = {
    "fifo0": "FIFO0 FMP", "fifo1": "FIFO1 FMP", "inak": "CAN_MSR.INAK", "slak": "CAN_MSR.SLAK",
    "finit": "CAN_FMR.FINIT", "boff": "CAN_ESR.BOFF", "lec": "CAN_ESR.LEC", "fmpie0": "CAN_IER.FMPIE0",
    "fmpie1": "CAN_IER.FMPIE1", "loopback": "环回通过", "bus_tx": "对端持续发帧",
    "btr": "CAN_BTR", "pclk1": "PCLK1（Hz）", "target_bitrate": "目标波特率（bit/s）",
    "prescaler": "HAL Prescaler", "bs1": "HAL BS1（tq）", "bs2": "HAL BS2（tq）", "sjw": "HAL SJW（tq）",
}
REGISTER_FIELDS = {
    "RF0R": {"FMP0": "fifo0"}, "RF1R": {"FMP1": "fifo1"}, "MSR": {"INAK": "inak", "SLAK": "slak"},
    "FMR": {"FINIT": "finit"}, "ESR": {"BOFF": "boff", "LEC": "lec"},
    "IER": {"FMPIE0": "fmpie0", "FMPIE1": "fmpie1"},
}
LIMITS = {
    "fifo0": 3, "fifo1": 3, "lec": 7, "btr": 0xFFFFFFFF, "pclk1": 36_000_000, "target_bitrate": 1_000_000,
    "prescaler": 1024, "bs1": 16, "bs2": 8, "sjw": 4,
}
REGISTER = re.compile(
    r"(?im)^\s*(?:readback\s+|实测\s*)?CAN1?(_|->)(MSR|FMR|RF0R|RF1R|IER|ESR|BTR)\s*[:=]\s*"
    r"(0x[0-9a-f]{1,8}|[0-9]{1,10})\b\s*(;)?",
)
FIFO = re.compile(r"\b(?:fifo\s*([01])(?:\s*的?\s*fmp)?|fmp\s*([01]))\s*[:=是为]\s*([0-3])\b", re.I | re.ASCII)
FLAG = re.compile(r"\b(?:CAN_[A-Z0-9]+\.)?(INAK|SLAK|FINIT|BOFF|FMPIE[01]|LEC)\s*[:=]\s*([0-7])\b", re.I)
LOOP = re.compile(r"(?:环回|回环|loopback)\s*(?:测试\s*)?(未通过|没通过|失败|不通|通过|成功|正常)", re.I)
BUS = re.compile(r"(?:对端|发送端)\s*(未发帧|没有发帧|持续发帧|持续发送|有帧)", re.I)
MEASURE = re.compile(r"(PCLK1|目标波特率)\s*[:=]\s*(\d{1,8}(?:\.\d{1,6})?)\s*(MHz|kHz|Hz|Mbit/s|kbit/s|bit/s|kbps|bps)", re.I)
HAL = re.compile(
    r"\.Init\.(Prescaler|TimeSeg1|TimeSeg2|SyncJumpWidth)\s*=\s*(?:CAN_(?:BS1|BS2|SJW)_)?(\d{1,4})(?:TQ)?\s*;",
    re.I,
)
HAL_KEYS = {"prescaler": "prescaler", "timeseg1": "bs1", "timeseg2": "bs2", "syncjumpwidth": "sjw"}
SCALE = {"mhz": 1_000_000, "khz": 1000, "hz": 1, "mbit/s": 1_000_000, "kbit/s": 1000, "bit/s": 1, "kbps": 1000, "bps": 1}


class Observation(BaseModel):
    value: int = Field(ge=0, le=0xFFFFFFFF, strict=True)
    origin: Literal["observed", "configured"]
    excerpt: str = Field(max_length=160)


class DiagnoseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=12_000)
    observations: dict[ObservationKey, Observation] = Field(default_factory=dict, max_length=len(LABELS))


def _observations(request: DiagnoseRequest) -> dict:
    values = {}
    text = unicodedata.normalize("NFKC", request.text)
    events = []

    def emit(match, key, value, origin="observed"):
        if 0 <= value <= LIMITS.get(key, 1):
            events.append((match.start(), key, Observation(value=value, origin=origin, excerpt=match[0].strip()[:160])))

    for key, observation in request.observations.items():
        if observation.value <= LIMITS.get(key, 1):
            values[key] = observation
    for match in REGISTER.finditer(text):
        raw = int(match[3], 16 if match[3].lower().startswith("0x") else 10)
        configuration = bool(match[4]) and not re.match(r"\s*(?:readback|实测)", match[0], re.I)
        if configuration or raw > 0xFFFFFFFF:
            continue
        name = match[2].upper()
        register = get_register(name)
        if name == "BTR":
            emit(match, "btr", raw)
        else:
            for field, key in REGISTER_FIELDS[name].items():
                emit(match, key, register.field(field).extract(raw))
    for match in FIFO.finditer(text):
        emit(match, "fifo" + (match[1] or match[2]), int(match[3]))
    for match in FLAG.finditer(text):
        emit(match, match[1].lower(), int(match[2]))
    for match in LOOP.finditer(text):
        emit(match, "loopback", int(match[1] in {"通过", "成功", "正常"}))
    for match in BUS.finditer(text):
        emit(match, "bus_tx", int(match[1] in {"持续发帧", "持续发送", "有帧"}))
    for match in MEASURE.finditer(text):
        key = "pclk1" if match[1].upper() == "PCLK1" else "target_bitrate"
        unit = match[3].lower()
        number = Fraction(match[2]) * SCALE[unit]
        if number.denominator == 1 and number > 0 and ((key == "pclk1") == unit.endswith("hz")):
            emit(match, key, int(number), "observed" if key == "pclk1" else "configured")
    for match in HAL.finditer(text):
        if int(match[2]) > 0:
            emit(match, HAL_KEYS[match[1].lower()], int(match[2]), "configured")
    for _, key, observation in sorted(events, key=lambda event: event[0]):
        values[key] = observation
    return values


def diagnose(request: DiagnoseRequest) -> dict:
    values = _observations(request)
    sources = []
    candidates = []
    next_steps = []

    def add(target, text, *references):
        ids = []
        for hit in references:
            if hit not in sources:
                sources.append(hit)
            ids.append(sources.index(hit) + 1)
        target.append({"text": text, "citations": ids})

    def actual(key):
        item = values.get(key)
        return item.value if item and item.origin == "observed" else None

    fifo = [(n, actual(f"fifo{n}")) for n in (0, 1)]
    pending = [n for n, count in fifo if count]
    if actual("inak") == 1 or actual("slak") == 1:
        add(candidates, "CAN_MSR 表明控制器仍确认初始化或睡眠，优先核对模式切换。", NORMAL.hit())
        add(next_steps, "确认 CAN_MCR.INRQ/SLEEP 已清零，再读 CAN_MSR.INAK/SLAK。", NORMAL.hit())
    if actual("finit") == 1:
        add(candidates, "CAN_FMR.FINIT=1，接收正处于滤波初始化阶段。", NORMAL.hit())
        add(next_steps, "完成滤波配置后核对 FINIT 已清零，再采一次 FIFO。", NORMAL.hit())
    if actual("boff") == 1:
        hit = register_hit(get_register("ESR"))
        add(candidates, "ESR.BOFF=1 表示控制器处于 Bus-Off。该状态不能单独定位根因。", hit)
        add(next_steps, "记录 ESR 的 TEC、REC、LEC 和外部总线波形，判断错误来源。", hit)

    if pending:
        for n in pending:
            add(candidates, f"FIFO{n} 已收到帧。若应用仍无回调，排查对应 FIFO 的读取与中断路径。", RECEPTION.hit())
            if actual(f"fmpie{n}") == 0:
                add(next_steps, f"核对 CAN_IER.FMPIE{n}，当前读数为 0。用轮询验证输出邮箱读取。", RECEPTION.hit())
            else:
                add(next_steps, f"记录 FIFO{n} 回调和输出邮箱读数，读取后通过 RFOM 释放邮箱。", RECEPTION.hit())
    elif all(count == 0 for _, count in fifo):
        add(candidates, "两个 FIFO 当前都没有待处理帧。单次 FMP 快照无法区分尚未接收、滤波未通过或已被软件取走。", RECEPTION.hit())
        if actual("loopback") == 1:
            add(candidates, "环回通过支持内部路径和本次滤波匹配。外部 CANRX 路径仍需实测。", LOOPBACK.hit())
        if actual("bus_tx") != 1:
            add(next_steps, "先确认正常模式下对端持续发送，并记录一帧 CANRX 波形。", LOOPBACK.hit())
        add(next_steps, "在对端持续发送时读取两个 FIFO 的 FMP，并核对滤波组激活与 FIFO 分配。", FILTER_FIFO.hit())
    else:
        missing = "、".join(f"FIFO{n}" for n, count in fifo if count is None)
        add(next_steps, f"补充 {missing} 的 FMP 实测值。可以直接粘贴 CAN_RF0R/CAN_RF1R 的读回日志。", RECEPTION.hit())

    clock, btr = actual("pclk1"), actual("btr")
    target = values.get("target_bitrate")
    if clock and btr is not None:
        register = get_register("BTR")
        brp, bs1, bs2 = [register.field(name).extract(btr) + 1 for name in ("BRP", "TS1", "TS2")]
        bitrate = Fraction(clock, brp * (1 + bs1 + bs2))
        if target and bitrate != target.value:
            add(candidates, f"读回 CAN_BTR 算得 {float(bitrate):g} bit/s，与目标 {target.value} bit/s 不同。", PCLK1.hit(), TIMING.hit())
            add(next_steps, "用位时序计算器按实测 PCLK1 复核配置，并在板上确认总线位宽。", BTR.hit(), TIMING.hit())
        elif not target:
            add(next_steps, f"读回值对应 {float(bitrate):g} bit/s，请补充对端目标波特率以便比对。", TIMING.hit())
    if any(key in values for key in ("prescaler", "bs1", "bs2", "sjw")) and btr is None:
        add(next_steps, "HAL Init 代码是配置意图。读回 CAN_BTR，并补充实际 PCLK1。", BTR.hit(), PCLK1.hit())

    return {
        "observations": values,
        "labels": {key: LABELS[key] for key in values},
        "confirmed": [{"label": LABELS[key], **item.model_dump()} for key, item in values.items() if item.origin == "observed"],
        "configured": [{"label": LABELS[key], **item.model_dump()} for key, item in values.items() if item.origin == "configured"],
        "candidates": candidates, "next_steps": next_steps,
        "citations": [{**hit, "citation_id": i} for i, hit in enumerate(sources, 1)],
    }
