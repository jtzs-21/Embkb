"""Selected bxCAN register layouts for STM32F103C8T6."""

from dataclasses import dataclass

DEVICE = "STM32F103C8T6"
CAN_BASE = 0x40006400
DFP_URL = "https://www.keil.com/pack/Keil.STM32F1xx_DFP.2.4.1.pack"
SVD_SHA256 = "1d92b65aaf397a18a599fb6a840812015ad379cdcc0cc3687f673f63e7445367"


@dataclass(frozen=True)
class Field:
    name: str
    bit: int
    width: int

    def extract(self, value: int) -> int:
        return (value >> self.bit) & ((1 << self.width) - 1)


@dataclass(frozen=True)
class Register:
    name: str
    offset: int
    reset: int
    page: int
    fields: tuple[Field, ...]

    def field(self, name: str) -> Field | None:
        return next((item for item in self.fields if item.name == name.upper()), None)


def _register(name, offset, reset, page, fields):
    return Register("CAN_" + name, offset, reset, page, tuple(Field(*field) for field in fields))


# Layout: Keil STM32F1xx_DFP 2.4.1, SVD/STM32F103xx.svd v1.3 (hash above).
# Reset values: RM0008 Rev 9. The SVD declares zero even for MCR, MSR, BTR and FMR.
REGISTERS = {item.name: item for item in (
    _register("MCR", 0x00, 0x00010002, 562, (
        ("INRQ", 0, 1), ("SLEEP", 1, 1), ("TXFP", 2, 1), ("RFLM", 3, 1), ("NART", 4, 1), ("AWUM", 5, 1),
        ("ABOM", 6, 1), ("TTCM", 7, 1), ("RESET", 15, 1), ("DBF", 16, 1),
    )),
    _register("MSR", 0x04, 0x00000C02, 564, (
        ("INAK", 0, 1), ("SLAK", 1, 1), ("ERRI", 2, 1), ("WKUI", 3, 1), ("SLAKI", 4, 1),
        ("TXM", 8, 1), ("RXM", 9, 1), ("SAMP", 10, 1), ("RX", 11, 1),
    )),
    _register("RF0R", 0x0C, 0, 567, (("FMP0", 0, 2), ("FULL0", 3, 1), ("FOVR0", 4, 1), ("RFOM0", 5, 1))),
    _register("RF1R", 0x10, 0, 568, (("FMP1", 0, 2), ("FULL1", 3, 1), ("FOVR1", 4, 1), ("RFOM1", 5, 1))),
    _register("IER", 0x14, 0, 569, (
        ("TMEIE", 0, 1), ("FMPIE0", 1, 1), ("FFIE0", 2, 1), ("FOVIE0", 3, 1),
        ("FMPIE1", 4, 1), ("FFIE1", 5, 1), ("FOVIE1", 6, 1), ("EWGIE", 8, 1), ("EPVIE", 9, 1),
        ("BOFIE", 10, 1), ("LECIE", 11, 1), ("ERRIE", 15, 1), ("WKUIE", 16, 1), ("SLKIE", 17, 1),
    )),
    _register("ESR", 0x18, 0, 570, (
        ("EWGF", 0, 1), ("EPVF", 1, 1), ("BOFF", 2, 1), ("LEC", 4, 3), ("TEC", 16, 8), ("REC", 24, 8),
    )),
    _register("BTR", 0x1C, 0x01230000, 571, (
        ("BRP", 0, 10), ("TS1", 16, 4), ("TS2", 20, 3), ("SJW", 24, 2), ("LBKM", 30, 1), ("SILM", 31, 1),
    )),
    _register("FMR", 0x200, 0x2A1C0E01, 579, (("FINIT", 0, 1),)),
    _register("FM1R", 0x204, 0, 580, ((f"FBM{i}", i, 1) for i in range(14))),
    _register("FS1R", 0x20C, 0, 580, ((f"FSC{i}", i, 1) for i in range(14))),
    _register("FFA1R", 0x214, 0, 581, ((f"FFA{i}", i, 1) for i in range(14))),
    _register("FA1R", 0x21C, 0, 581, ((f"FACT{i}", i, 1) for i in range(14))),
)}


def get_register(name: str) -> Register | None:
    key = name.strip().upper()
    key = key.removeprefix("CAN1->").removeprefix("CAN->").removeprefix("CAN1_").removeprefix("CAN_")
    return REGISTERS.get("CAN_" + key)
