"""Versioned chip documents and precise bxCAN facts."""

import re

from embkb.core.stm32_registers import CAN_BASE, DEVICE, DFP_URL, REGISTERS, SVD_SHA256, Register, get_register

CAN_SCOPE = "stm32f103c8t6-can"
CAN_PACK_VERSION = "1.1.0"
RM0008_URL = "https://www.keil.com/dd/docs/datashts/st/stm32f10xxx.pdf"
RM0008_REVISION = "RM0008 Rev 9"
DS5319_URL = "https://www.st.com/resource/en/datasheet/stm32f103c8.pdf"
ES096_URL = "https://www.st.com/resource/en/errata_sheet/CD00190234-.pdf"

CHIP_DOCUMENTS = (
    {"kind": "reference", "title": "参考手册", "version": RM0008_REVISION, "url": RM0008_URL},
    {"kind": "datasheet", "title": "数据手册", "version": "DS5319 Rev 20", "url": DS5319_URL},
    {"kind": "errata", "title": "器件勘误", "version": "ES096 Rev 15", "url": ES096_URL},
    {"kind": "svd", "title": "CMSIS-SVD", "version": "Keil STM32F1xx_DFP 2.4.1 / SVD 1.3", "url": DFP_URL,
     "member": "SVD/STM32F103xx.svd", "sha256": SVD_SHA256},
)
SILICON_REV_IDS = {"0x0000": "A", "0x2000": "B", "0x2001": "Z", "0x2003": "Y / X / 1 / 2 / 3"}
TTCM_NOTE = "ES096 说明此料号不支持 bxCAN 时间触发通信模式，时间戳不可用，CAN_MCR.TTCM 应保持为 0。"

_TOKEN = re.compile(r"(?<![a-z0-9])(?:can1?(?:_|->))?[a-z]+[0-9]*[a-z]*", re.I)
_EXACT = re.compile(r"\s*((?:can1?(?:_|->))?[a-z]+[0-9]*[a-z]*)(?:\.([a-z][a-z0-9]+))?\s*[?？]?\s*", re.I)
_LOOKUP_WORDS = re.compile(r"复位值|默认值|地址|偏移|哪一位|位宽|位域|第几位|bit\s*位置", re.I)
_FIELD_AFTER = re.compile(r"^\.([a-z][a-z0-9]+)", re.I)


def _manual_hit(source: str, revision: str, section: str, url: str, page: int, text: str) -> dict:
    return {"source": source, "source_revision": revision, "source_section": section,
            "source_url": f"{url}#page={page}", "page_start": page, "page_end": page, "text": text}


def errata_hit(*, identity: bool = False) -> dict:
    if identity:
        return _manual_hit("ST ES096", "ES096 Rev 15", "表 2 · 硅片修订版", ES096_URL, 1,
                           "STM32F103x8/B 修订版由 DBGMCU_IDCODE.REV_ID 给出。"
                           + "；".join(f"{code}：{revision}" for code, revision in SILICON_REV_IDS.items()))
    return _manual_hit("ST ES096", "ES096 Rev 15", "2.11.1 · bxCAN 时间触发模式", ES096_URL, 23, TTCM_NOTE)


def datasheet_hit() -> dict:
    return _manual_hit(
        "ST DS5319", "DS5319 Rev 20", "器件摘要", DS5319_URL, 1,
        "STM32F103C8 属于 STM32F103x8，搭载 Cortex-M3，具有 64 KB Flash、20 KB SRAM 和经典 CAN 外设。",
    )


def register_hit(register: Register) -> dict:
    fields = "、".join(f"{field.name}（低位 {field.bit}，宽度 {field.width}）" for field in register.fields)
    text = (f"{register.name} 地址 0x{CAN_BASE + register.offset:08X}，偏移 0x{register.offset:X}，"
            f"RM0008 所列复位值 0x{register.reset:08X}。{fields}。")
    if register.name == "CAN_FMR":
        text += "CAN2SB 仅互联型器件适用，在该料号属于保留位。"
    return _manual_hit("ST RM0008", RM0008_REVISION, register.name, RM0008_URL, register.page, text)


def register_details(register: Register, field_name: str | None = None, value: int | None = None) -> dict:
    fields = [field for field in register.fields if field_name is None or field.name == field_name.upper()]
    return {
        "name": register.name, "address": f"0x{CAN_BASE + register.offset:08X}", "offset": f"0x{register.offset:X}",
        "reset": f"0x{register.reset:08X}", "fields": [
            {"name": field.name, "bit": field.bit, "width": field.width, "reset": field.extract(register.reset),
             "value": field.extract(value) if value is not None else None} for field in fields
        ],
        "source": register_hit(register),
        "errata": errata_hit() if register.name == "CAN_MCR" and field_name in (None, "TTCM") else None,
    }


def match_register_question(question: str) -> tuple[Register, str | None] | None:
    exact = _EXACT.fullmatch(question)
    if exact and (register := get_register(exact[1])):
        return register, exact[2]
    if not _LOOKUP_WORDS.search(question):
        return None
    matches = [(token, register) for token in _TOKEN.finditer(question) if (register := get_register(token[0]))]
    if len(matches) != 1:
        return None
    token, register = matches[0]
    field = _FIELD_AFTER.match(question[token.end():])
    if field:
        return register, field[1]
    mentioned = [item.name for item in register.fields
                 if re.search(fr"(?<![a-z0-9_]){item.name}(?![a-z0-9_])", question, re.I)]
    return register, mentioned[0] if len(mentioned) == 1 else None


def register_answer(register: Register, field_name: str | None = None, *, include_errata: bool = True) -> tuple[str, list[dict]]:
    hits = [register_hit(register)]
    if field_name:
        field = register.field(field_name)
        if not field:
            return f"{DEVICE} 的 {register.name} 没有名为 {field_name.upper()} 的位域[1]。", hits
        bits = str(field.bit) if field.width == 1 else f"{field.bit + field.width - 1}:{field.bit}"
        answer = f"`{register.name}.{field.name}` 是位 **{bits}**，宽度 {field.width} 位，复位为 {field.extract(register.reset)}[1]。"
        if include_errata and (register.name, field.name) == ("CAN_MCR", "TTCM"):
            answer += f"\n\n{TTCM_NOTE[:-1]}[2]。"
            hits.append(errata_hit())
        return answer, hits
    info = register_details(register)
    return (f"`{register.name}` 的地址为 `{info['address']}`，偏移 `{info['offset']}`，"
            f"手册所列复位值为 `{info['reset']}`[1]。"), hits


def chip_catalog() -> dict:
    return {"device": DEVICE, "version": CAN_PACK_VERSION, "documents": CHIP_DOCUMENTS,
            "silicon_revisions": SILICON_REV_IDS, "registers": list(REGISTERS)}
