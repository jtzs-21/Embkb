"""Version-aware checks for the built-in STM32F103 CAN documentation."""


def _case(case_id, question, page, section, facts, quotes):
    source = "ST RM0008"
    return {
        "id": case_id, "question": question, "category": "single_fact", "domain": "bxCAN",
        "expected_behavior": "answer", "acceptable_behaviors": ["answer"],
        "history": [], "answerable": True, "must_include_points": facts,
        "reference_answer": ["；".join(facts)], "forbidden_claims": [],
        "must_retrieve_sources": [source], "scope": "stm32f103c8t6-can",
        "supporting_passages": [{"doc_id": source, "page": page, "section": section, "quote": quote}
                                for quote in quotes],
    }


CAN_CASES = (
    _case("can-btr-reset", "STM32F103C8T6 的 CAN_BTR 复位值是多少？", 571, "CAN_BTR",
          ["CAN_BTR 复位值为 0x01230000"], ["0x0123 0000"]),
    _case("can-fmr-finit", "STM32F103C8T6 的 CAN_FMR.FINIT 在第几位？", 579, "CAN_FMR",
          ["FINIT 是 CAN_FMR 的第 0 位"], ["Bit 0 FINIT"]),
    _case("can-rf0r-fmp", "STM32F103C8T6 的 CAN_RF0R.FMP0 位域宽多少？", 567, "CAN_RF0R",
          ["FMP0 位于 CAN_RF0R 的位 1:0，宽度 2 位"], ["FMP0[1:0]"]),
)
