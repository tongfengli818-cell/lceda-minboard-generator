"""R8 Classic 可变尺寸版原生图页。四列沿用 R02，主控和排针增加高度。

只消费 plan 的物理针网，不分配排针或修改板级电路。页面坐标单位为 10 mil，
电气锚点落在 50 mil 网格；板框尺寸只作为标题数据，不缩放原理图。
"""

from ..schematic import box, text
from .classic_sheet import (
    connector_panel,
    controls,
    indicators_and_ports,
    panel,
    quad_panel,
)


def usb(s):
    """R02 的 USB 电路整体上移 200 单位，与 R8 的首脚基线对齐。"""
    panel(s, 2, 1140, 750, "03    USB Type-C    /    USB 2.0 FS")
    s.at("J1", 910, 1055)
    for side, contacts in ((-1, (2, 4, 6, 5)), (1, (11, 9, 8, 7))):
        for i in contacts:
            s.stub("J1", i, "Left" if side < 0 else "Right", 20)
        x = 910 + side * 105
        for y in (935, 920, 905):
            s.path("GND", (910 + side * 85, y), (x, y))
        s.path("GND", (x, 935), (x, 895))
        s.mark("GND", x, 895)
    for x, ref, name in ((805, "R8", "CC1"), (910, "R9", "CC2")):
        s.at(ref, x, 815, align="right")
        s.path(name, (x, 835), (x, 845), (x - 15, 845))
        s.mark(name, x - 15, 845)
        s.path("GND", (x, 795), (x, 785))
        s.mark("GND", x, 785)
    s.at("R7", 1015, 815, align="right", angle=180)
    s.path("+3V3", (1015, 835), (1015, 845))
    s.mark("+3V3", 1015, 845)
    s.path("PA12", (1015, 795), (1015, 785), (1000, 785))
    s.mark("PA12", 1000, 785)


def supply(s):
    """保持 R02 供电和后备电源逐脚连接，仅为增高的页面整体上移。"""
    panel(s, 3, 1140, 950, "04    供电    /    5 V 转 3.3 V")
    s.at("D4", 1185, 1055, align="horizontal")
    s.path("VBUS", s.ends["D4", 2], (1140, 1055), (1140, 1070))
    s.mark("VBUS", 1140, 1070)
    s.at("U2", 1335, 1055)
    s.path("+5V", s.ends["D4", 1], s.ends["U2", 1])
    s.path("+5V", s.ends["U2", 3], (1255, 1035), (1255, 1055))
    s.path("+3V3", s.ends["U2", 5], (1435, 1055))
    for x, cap, rail in ((1235, "C11", "+5V"), (1435, "C12", "+3V3")):
        s.at(cap, x, 1015, align="right")
        s.path(rail, (x, 1035), (x, 1055), (x, 1070))
        s.mark(rail, x, 1070)
        s.path("GND", (x, 995), (x, 990))
    s.path("GND", (1235, 990), (1435, 990))
    s.path("GND", s.ends["U2", 2], (1335, 990), (1335, 980))
    s.mark("GND", 1335, 980)

    panel(s, 3, 940, 750, "05    后备供电    /    RTC")
    s.at("D3", 1300, 845)
    for pin, length in ((1, 60), (2, 25)):
        s.stub("D3", pin, length=length)
    s.at("C1", 1400, 815, align="right")
    s.path("VBAT", s.ends["D3", 3], (1400, 845))
    s.path("VBAT", (1400, 835), (1400, 860))
    s.mark("VBAT", 1400, 860)
    s.path("GND", (1400, 795), (1400, 785))
    s.mark("GND", 1400, 785)
    text(s.doc, 1130, 777, "VB 与 +3V3 经双肖特基管隔离。", 10)


def clocks_and_bypass(s):
    """沿用双晶体和模拟滤波；C16 为第四对数字电源补独立去耦。"""
    panel(s, 2, 740, 240, "06    外部时钟    /    HSE 3225    ·    LSE 3215")
    for y, ref, caps, nets in (
        (665, "X1", ("C3", "C5"), ("PD0", "PD1")),
        (430, "X2", ("C4", "C6"), ("PC14", "PC15")),
    ):
        s.at(ref, 910, y, align=(910, y + 36, 910, y + 23, "CENTER_MIDDLE"))
        for side, cap, net in zip((-1, 1), caps, nets, strict=True):
            x = 910 + side * 60
            s.at(cap, x, y - 30, align="right")
            s.path(net, (910 + side * 30, y), (910 + side * 80, y))
            s.mark(net, 910 + side * 80, y, "Left" if side < 0 else "Right")
            s.path(net, (x, y), (x, y - 10))
            s.path("GND", (x, y - 50), (x, y - 55))
        s.path("GND", (850, y - 55), (970, y - 55))
        if ref == "X1":
            for x in (900, 920):
                s.path("GND", (x, y - 25), (x, y - 55))
        s.path("GND", (910, y - 55), (910, y - 60))
        s.mark("GND", 910, y - 60)
    text(s.doc, 740, 550, "PD0、PD1 与 HSE 共用，复用前移除外部晶体支路。", 10)
    text(s.doc, 740, 284, "PC14、PC15 与 LSE 共用，复用前停用低速晶体。", 10)

    panel(s, 3, 740, 240, "07    数字去耦与模拟电源滤波")
    s.bank(["C7", "C8", "C9", "C16", "C15"], [1165, 1230, 1295, 1360, 1425], 655, 1295)
    text(s.doc, 1130, 565, "C7 / C8 / C9 → U1 的 32 / 48 / 64 脚。", 10)
    text(s.doc, 1130, 540, "C16 → VDD_4（19 脚），四组各有 100 nF 去耦。", 10)
    s.bank(["C10", "C14"], [1340, 1420], 405, 1380, net="VDDA")
    s.at("FB1", 1260, 435, align="horizontal")
    s.path("+3V3", (1240, 435), (1180, 435), (1180, 445))
    s.mark("+3V3", 1180, 445)
    s.path("VDDA", (1280, 435), (1340, 435))
    text(s.doc, 1130, 284, "VSSA 与 VSS_1 … VSS_4 均接 GND。", 10)


def draw(s):
    """输出完整的 R8 单页；PCB 连接和通道由调用方使用同一 plan 核对。"""
    box(s.doc, 0, 1195, 1510, 0, color="#30566C")
    text(s.doc, 22, 1167, "R8 CLASSIC     /     STM32F103R8T6    最小系统板", 17, "#1C4058")
    board = s.plan["board"]
    text(
        s.doc,
        965,
        1167,
        f"{board['width_mm']:g} × {board['height_mm']:g} mm     ·     USB-C     ·     8 MHz  /  32.768 kHz     ·     51 GPIO      |      REV 02",
        12,
    )
    quad_panel(s, 1140)
    connector_panel(s, 1140)
    usb(s)
    supply(s)
    clocks_and_bypass(s)
    controls(s)
    indicators_and_ports(s)
    return s.finish()
