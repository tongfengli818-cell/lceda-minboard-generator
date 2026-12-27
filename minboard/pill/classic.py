"""C8 Classic Type-C 的装配表。以 USB 口向左的顶视图给出坐标，单位 mm。

采用经典双排孔接口、两只启动跳帽和 PC13 灯。Type-C、稳压器和背面补充
接点使用独立设计，外形参考尺寸不代表所有市售板的安装包络。
"""

from ..chips import C8
from .design import ALIAS, CLASSIC, headers

# R02 只调整贴片位置与朝向。坐标沿用上面的顶视约定，绝不重编号或旋转针网。
R02_PLACEMENT = {
    "R7": (9.80, 9.65, 270),
    "R8": (8.55, 13.21, 90),
    "R9": (8.55, 9.65, 270),
    "FB1": (24.81, 12.78, 90),
    "C14": (25.81, 12.78, 270),
    "C10": (26.81, 12.78, 270),
    "C15": (22.30, 14.01, 180),
    "C2": (26.50, 15.05, 0),
    "C1": (32.25, 11.50, 90),
    "C9": (32.25, 9.20, 270),
    "R3": (29.35, 9.20, 270),
    "D3": (42.22, 11.75, 270),
    "R5": (44.75, 12.56, 90),
    "C7": (19.39, 12.95, 90),
    "R6": (20.55, 15.87, 0),
}


def populate(emit, *, revision):
    """将经典板装配到公用针网模型。底面方位由 add 统一镜像，禁止再次翻脚。"""

    def add(ref, value, pkg, nets, x, y, angle, role, **options):
        # 先更新装配坐标，再按封装几何计算焊盘，避免图元与回读基准不一致。
        if revision == 2:
            x, y, angle = R02_PLACEMENT.get(ref, (x, y, angle))
        emit(ref, value, pkg, nets, x, y, angle, role, **options)

    p1, p2, p3, p4 = headers(CLASSIC)
    add("U1", C8.name, "LQFP48", [ALIAS.get(pin, pin) for pin in C8.pins], 25.80, 11.43, 225, "主控")
    add("P1", "1x20", "HDR20-P2.54", p1, 26.67, 19.05, 180, "上排，SWD 端为 1")
    add("P2", "1x20", "HDR20-P2.54", p2, 26.67, 3.81, 180, "下排，SWD 端为 1")
    add("P3", "SWD", "HDR4-RA-P2.54", p3, 47.90, 11.43, 90, "弯针，朝右出线")
    add("P4", "IO TAP", "TP3-P2.54", p4, 27.58, 16.48, 90, "背面焊接点，非排针", bottom=True, fit=False)
    add(
        "J1",
        "USB4105-GF-A",
        "USB4105",
        "GND VBUS - CC1 PA11 PA12 PA11 PA12 CC2 - VBUS GND GND GND GND GND",
        0,
        11.43,
        0,
        "USB 2.0 FS，SBU1/2 空置，两只定位孔不镀铜",
    )
    add(
        "JP1",
        "BOOT0/1",
        "JP2X3",
        "+3V3 +3V3 BOOT0 B1_SEL GND GND",
        13.50,
        14.73,
        0,
        "两只跳帽，默认 3–5 和 4–6",
    )
    add("SW1", "RESET", "SKRP", "NRST NRST GND GND", 13.50, 8.08, 0, "复位")
    add("D1", "GREEN", "LED0603", "PC13 LED_B", 44.75, 8.20, 90, "PC13 低电平点亮")
    add("D2", "RED", "LED0603", "GND LED_P", 44.75, 14.66, 90, "电源指示")
    add(
        "X1",
        "8MHz",
        "X3225-YSX321SL",
        "PD0 GND PD1 GND",
        33.67,
        15.60,
        0,
        "YSX321SL，选 CL 12 pF，2/4 脚接地",
    )
    add("X2", "32.768kHz", "X3215-FC135", "PC14 PC15", 35.93, 11.97, 0, "FC-135R，选 CL 7 pF 低 ESR 版本")
    add(
        "U2",
        "ME6211C33M5G-N",
        "SOT23-5",
        "+5V GND +5V - +3V3",
        12.10,
        7.75,
        90,
        "3.3 V 稳压，CE 接输入",
        bottom=True,
    )
    add("D3", "BAT54C", "SOT23-CC", "+3V3 VB VBAT", 42.22, 11.82, 270, "后备电源双二极管", bottom=True)
    add("D4", "B5819WS", "D-SOD323", "+5V VBUS", 4.55, 7.85, 90, "USB 供电隔离，K 接 +5V", bottom=True)
    add("FB1", "1k@100MHz", "FB0402", "+3V3 VDDA", 24.92, 12.78, 90, "模拟电源磁珠", bottom=True)

    def cap(n, value, net, x, y, angle=0, kind="0402"):
        add(
            f"C{n}",
            value,
            "C" + kind,
            [net, "GND"],
            x,
            y,
            angle,
            "晶振负载，需按实际 CL 和寄生电容调试" if n in (3, 4, 5, 6) else "滤波 / 去耦",
            bottom=True,
        )

    cap(1, "100n", "VBAT", 32.14, 11.40)
    cap(2, "100n", "NRST", 26.45, 15.07, 0)
    # 两端各取 2 × (CL − Cstray)，按等效寄生 4 pF 暂估。排针、测试点和实际晶体改变后须重测。
    cap(3, "16p", "PD0", 33.07, 14.75, 0)
    cap(5, "16p", "PD1", 35.27, 16.45, 0)
    cap(4, "6p", "PC14", 34.68, 12.47, 90)
    cap(6, "6p", "PC15", 37.11, 13.35, 0)
    cap(7, "100n", "+3V3", 19.39, 13.01, 90)
    cap(8, "100n", "+3V3", 24.76, 5.66, 180)
    cap(9, "100n", "+3V3", 31.92, 9.27, 270)
    cap(10, "100n", "VDDA", 27.46, 13.28)
    cap(11, "10u", "+5V", 9.65, 7.58, 90, "0603")
    cap(12, "10u", "+3V3", 14.56, 7.58, 90, "0603")
    cap(14, "1u", "VDDA", 25.92, 12.78, 270)
    cap(15, "4.7u", "+3V3", 22.30, 14.16, 180, "0603")

    def res(n, value, nets, x, y, angle, role, *, bottom=True):
        add(f"R{n}", value, "R0402", nets, x, y, angle, role, bottom=bottom)

    res(1, "1.5k", "+3V3 LED_B", 44.75, 8.20, 270, "PC13 灯限流")
    res(3, "10k", "BOOT0 GND", 29.35, 8.35, 270, "BOOT0 下拉")
    res(5, "1.5k", "+3V3 LED_P", 44.75, 12.36, 90, "电源灯限流")
    res(6, "10k", "B1_SEL PB2", 21.05, 15.87, 0, "BOOT1 选择与 PB2 之间限流")
    res(7, "1.5k", "PA12 +3V3", 9.80, 9.79, 270, "USB FS 上拉", bottom=False)
    res(8, "5.1k", "CC1 GND", 8.46, 13.18, 90, "CC1 独立下拉", bottom=False)
    res(9, "5.1k", "CC2 GND", 8.55, 8.69, 270, "CC2 独立下拉", bottom=False)
