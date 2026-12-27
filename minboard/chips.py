"""器件数据。脚号从 1 开始，按 ST DS5319 Rev 20 表 5 的 LQFP 列分别录入。"""

from dataclasses import dataclass


class Conflict(ValueError):
    """不能生成时带回稳定的错误码和工程对象，便于 CLI、脚本和人工复核。"""

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.issue = {"code": code, "message": message, **details}


@dataclass(frozen=True)
class Chip:
    """物理管脚序列与焊盘外沿尺寸。land_span_mm 取图 52、56 的外沿总跨度。"""

    name: str
    pins: tuple[str, ...]
    land_span_mm: float

    @property
    def package(self):
        return f"LQFP{len(self.pins)}"

    def pads(self):
        return {function: i for i, function in enumerate(self.pins, 1)}


# 按封装每边一行。不把振荡器脚当作上电即可使用的 PD0/PD1。
C8 = Chip("STM32F103C8T6", tuple("""
VBAT PC13 PC14 PC15 OSC_IN OSC_OUT NRST VSSA VDDA PA0 PA1 PA2
PA3 PA4 PA5 PA6 PA7 PB0 PB1 PB2 PB10 PB11 VSS_1 VDD_1
PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA13 VSS_2 VDD_2
PA14 PA15 PB3 PB4 PB5 PB6 PB7 BOOT0 PB8 PB9 VSS_3 VDD_3
""".split()), 9.70)

R8 = Chip("STM32F103R8T6", tuple("""
VBAT PC13 PC14 PC15 OSC_IN OSC_OUT NRST PC0 PC1 PC2 PC3 VSSA VDDA PA0 PA1 PA2
PA3 VSS_4 VDD_4 PA4 PA5 PA6 PA7 PC4 PC5 PB0 PB1 PB2 PB10 PB11 VSS_1 VDD_1
PB12 PB13 PB14 PB15 PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 PA13 VSS_2 VDD_2
PA14 PA15 PC10 PC11 PC12 PD2 PB3 PB4 PB5 PB6 PB7 BOOT0 PB8 PB9 VSS_3 VDD_3
""".split()), 12.70)

CHIPS = {c.name: c for c in (C8, R8)}
PROFILE = "3v3-hsi-swd-v1"

# 本模板锁定外部稳压 3.3 V、内部 HSI、无后备电池、从主 Flash 启动。
# BOOT1 在 BOOT0 为低时不参与选项，仍通过电阻下拉，避免直接短接 GPIO。
CORE = {"VBAT": "VCC3V3", "VDDA": "VCC3V3", "VSSA": "GND",
        "NRST": "NRST", "BOOT0": "BOOT0", "PB2": "BOOT1",
        "PA13": "SWDIO", "PA14": "SWCLK"}


def chip(name: str) -> Chip:
    """只接受完整订货号，避免把同名裸片或不同封装误套入表中。"""
    if not isinstance(name, str) or name not in CHIPS:
        raise Conflict("UNSUPPORTED_PART", "需要受支持的完整订货型号。", supported=list(CHIPS))
    return CHIPS[name]


def required(part: Chip) -> dict[str, str]:
    """逐个标记所有数字电源及地，目标封装新增的电源脚必须补齐。"""
    result = CORE.copy()
    for label in part.pins:
        if label.startswith("VSS_"):
            result[label] = "GND"
        elif label.startswith("VDD_"):
            result[label] = "VCC3V3"
    return result
