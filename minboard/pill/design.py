"""按 Blue Pill 各版公开接口与 ST DS5319 生成 C8 核心板的电气和机械约束。

只共享端子、电气功能和器件规格，本模板独立定义符号、封装和坐标。
晶振复用脚保留真实 MCU 脚号，板上引出与默认装配可否作 GPIO 分开表达。
"""

from collections import defaultdict
from math import cos, radians, sin

from ..chips import C8, Conflict
from ..eprj import uid

SIZE = 52.81, 20.78
NAME = "C8-Plus-STM32F103C8T6"
PROFILE = "c8-plus"
MINI = "c8-mini"
CLASSIC = "c8-classic"
AUTO = "classic-auto"
CLASSIC_SIZE = 53.34, 22.86
CLASSIC_R1_NAME = "C8-Classic-TypeC-STM32F103C8T6"
PROJECT_NAMES = {PROFILE: NAME, MINI: "C8-Mini-STM32F103C8T6", CLASSIC: "C8-Classic-TypeC-R02-STM32F103C8T6"}


def project_name(plan):
    """旧交付件没有 revision 字段，审计旧件时沿用原项目名和完整文件。"""
    if plan["profile"] == AUTO:
        board = plan["board"]
        return f'Classic-{plan["target"]}-{board["width_mm"]:g}x{board["height_mm"]:g}'
    if plan["profile"] == CLASSIC and "revision" not in plan:
        return CLASSIC_R1_NAME
    return PROJECT_NAMES[plan["profile"]]


def has_board_link(plan):
    """区分有显式工程关联的结果与仅有旧索引的存档板。"""
    return plan["schema"] == 3 or plan.get("revision") == 2


def board_size(profile):
    """不同机械版本单独校验板框，不能把完整布线缩放套用。"""
    return CLASSIC_SIZE if profile == CLASSIC else SIZE


# 精简版沿用原有位号和针序，去掉支路本身，不能只从 BOM 隐藏器件。
MINI_OMIT = frozenset({"SB1", "U3", "C13", "R10", "R2", "SW2", "R4", "D1", "R1"})
# 端子顺序来自 HDK/BluePillPlus_V11 Board Shape。两侧从 USB 端开始计数。
P1 = "+5V GND +3V3 NRST PB11 PB10 PB1 PB0 PA7 PA6 PA5 PA4 PA3 PA2 PA1 PA0 PC15 PC14 PC13 VB".split()
P2 = "PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA15 PB3 PB4 PB5 PB6 PB7 PB8 PB9 +5V GND +3V3".split()
P3 = "+3V3 PA13 PA14 GND".split()
P4 = "PB2 PD1 PD0".split()
ALIAS = {
    "OSC_IN": "PD0",
    "OSC_OUT": "PD1",
    "VSSA": "GND",
    **{f"VDD_{i}": "+3V3" for i in (1, 2, 3)},
    **{f"VSS_{i}": "GND" for i in (1, 2, 3)},
}
POWER = {"+3V3", "+5V", "VBAT", "VDDA", "VBUS", "VB", "GND"}
CONDITIONS = {
    "PC13": "备份域，遵守 DS5319 输出电流、频率及负载限制",
    "PC14": "需停用 LSE 并卸下 X2、C4、C6，受备份域输出限制",
    "PC15": "需停用 LSE 并卸下 X2、C4、C6，受备份域输出限制",
    "PA0": "KEY 通过 330 Ω 上拉，按下为高，使用时配置下拉",
    "PB2": "BOOT1 默认下拉，蓝灯高有效，复位采样时不得误拉高",
    "PA11": "与 USB D− 共用，作 GPIO 时断开 USB 数据连接",
    "PA12": "与 USB D+ 共用，作 GPIO 时断开 USB 并按需卸下 R7",
    "PA13": "SWDIO，释放调试端口后才作 GPIO，保留恢复下载手段",
    "PA14": "SWCLK，释放调试端口后才作 GPIO，保留恢复下载手段",
    **{n: "JTAG 复用，保留 SWD 时可单独释放 JTAG" for n in ("PA15", "PB3", "PB4")},
    **{n: "SPI1 与选装 U3 共用，默认不装 Flash" for n in ("PA4", "PA5", "PA6", "PA7")},
    **{n: "需停用 HSE，移除 X1、C3、C5，使用内部时钟并设置 AFIO_MAPR.PD01_REMAP" for n in ("PD0", "PD1")},
}


def headers(profile):
    """经典板顶视、USB 向左。方焊盘在 SWD 端，USB 端上排两只地脚。"""
    if profile == CLASSIC:
        return list(reversed(["GND", *P1[1:]])), list(reversed(P2)), P3, P4
    return P1, P2, P3, P4


def rotate(x, y, angle):
    """板级逆时针角度。斜放 LQFP 必须一起旋转焊盘长轴与焊盘中心。"""
    c, s = cos(radians(angle)), sin(radians(angle))
    return round(c * x - s * y, 7), round(s * x + c * y, 7)


def land(x, y, w, h, drill=0, *, slot=0, shape="RECT", angle=0, npth=False):
    """局部焊盘，单位 mm。槽长沿长轴，NPTH 定位孔无针脚、无镀铜。"""
    return dict(dx=x, dy=y, w=w, h=h, drill=drill, slot=slot, shape=shape, local_angle=angle, npth=npth)


def outline(package):
    """封装名与焊盘尺寸的唯一对照，顺序就是器件引脚序。"""
    if package == "LQFP48":
        # ST DS5319 图 52 推荐焊区，四侧逆时针编号，脚 1 在未旋转器件的左上。
        return [
            land(*rotate(-4.25, 2.75 - 0.5 * i, edge * 90), 1.2, 0.30, angle=edge * 90)
            for edge in range(4)
            for i in range(12)
        ]
    if package == "LQFP64":
        # DS5319 LQFP64 焊区，四排各 16 脚，0.5 mm 脚距，1 脚在左上。
        return [
            land(*rotate(-5.75, 3.75 - 0.5 * i, edge * 90), 1.2, 0.30, angle=edge * 90)
            for edge in range(4)
            for i in range(16)
        ]
    if package.startswith("HDR"):
        n = int(package[3:].split("-")[0])
        return [
            land(round((i - (n - 1) / 2) * 2.54, 4), 0, 1.7, 1.7, 1, shape="RECT" if not i else "ELLIPSE")
            for i in range(n)
        ]
    if package == "TP3-P2.54":
        return [land(0, y, 1.15, 1.15, shape="ELLIPSE") for y in (-2.54, 0, 2.54)]
    if package == "USB4105":
        # GCT USB4105 B4，板边 x=0，顶视图旋转到开口向左。成对电源引脚共用焊盘。
        finger = [3.2, 2.4, 1.75, 1.25, 0.75, 0.25, -0.25, -0.75, -1.25, -1.75, -2.4, -3.2]
        return (
            [land(7.355, y, 1.15, 0.6 if abs(y) > 2 else 0.3) for y in finger]
            + [
                land(x, y, length + 0.4, 1.0, 0.6, slot=length, shape="OVAL")
                for x, length in ((6.78, 1.7), (2.60, 1.4))
                for y in (4.32, -4.32)
            ]
            + [land(6.28, y, 0.65, 0.65, 0.65, shape="ELLIPSE", npth=True) for y in (2.89, -2.89)]
        )
    if package in ("SOT23-LDO", "SOT23-CC"):
        return [land(x, y, 0.75, 1.04) for x, y in ((-0.95, -1.10), (0.95, -1.10), (0, 1.10))]
    if package == "JP2X3":
        # 从 MCU 一端往 USB 数，1/2 高电平，3/4 选择，5/6 低电平。
        return [
            land(x, y, 1.65, 1.65, 1, shape="RECT" if (x, y) == (2.54, 1.27) else "ELLIPSE")
            for x in (2.54, 0, -2.54)
            for y in (1.27, -1.27)
        ]
    if package == "SOT23-5":
        return [
            land(x, y, 0.75, 1.04)
            for x, y in ((-0.95, -1.10), (0, -1.10), (0.95, -1.10), (0.95, 1.10), (-0.95, 1.10))
        ]
    if package == "SKRP":
        # ALPS SKRP 的 1/2、3/4 各为内部常通组，互相按下才接通。
        return [land(x, y, 1.05, 0.65) for y in (1.075, -1.075) for x in (-2.075, 2.075)]
    if package == "SOIC8-208":
        return [
            land(x, round(d * (1.905 - i * 1.27), 4), 1.65, 0.6)
            for x, d in ((-3.45, 1), (3.45, -1))
            for i in range(4)
        ]
    if package in ("X3225", "X3225-YSX321SL"):
        # 扬兴推荐焊盘宽 1.4、高 1.2 mm。与原模板中心距相同，铜边距须单独复核。
        w, h = (1.40, 1.20) if package == "X3225-YSX321SL" else (1.25, 1.05)
        return [land(x, y, w, h) for x, y in ((-1.1, -0.85), (1.1, -0.85), (1.1, 0.85), (-1.1, 0.85))]
    # 两焊盘通用器件，各自独立器件类型，极性器件的 1 脚为 K。
    spacing, w, h = {
        "C0402": (0.50, 0.55, 0.58),
        "R0402": (0.50, 0.55, 0.58),
        "FB0402": (0.50, 0.55, 0.58),
        "C0603": (0.78, 0.8, 0.9),
        "LED0603": (0.80, 0.82, 0.9),
        "D-SOD323": (1.22, 0.85, 0.95),
        "X3215": (1.25, 1.0, 1.65),
        "X3215-FC135": (1.25, 1.0, 1.8),
        "SJ-OPEN": (0.5, 0.70, 0.95),
    }[package]
    return [land(-spacing, 0, w, h), land(spacing, 0, w, h)]


def placed_part(ref, value, pkg, nets, x, y, angle, role, *, bottom=False, fit=True):
    """先按实际安装面镜像，再计算板级坐标。焊盘、孔和引脚编号不随板框缩放。"""
    pins = nets.split() if isinstance(nets, str) else nets
    pads = []
    for i, p in enumerate(outline(pkg), 1):
        # 底面元件按嘉立创从顶视图翻面，先映射局部坐标再按安装角旋转。
        dx, dy = rotate(p["dx"], -p["dy"] if bottom else p["dy"], angle)
        net = "" if p["npth"] else pins[i - 1]
        pads.append(
            dict(
                p,
                pad=i,
                net=net if net != "-" else "",
                x=round(x + dx, 7),
                y=round(y + dy, 7),
                a=(angle + p["local_angle"]) % 180,
            )
        )
    if len(pins) != sum(not p["npth"] for p in pads):
        raise Conflict("PAD_COUNT", f"{ref} 的物理脚数与封装不匹配")
    return dict(
            ref=ref,
            value=value,
            package=pkg,
            x=x,
            y=y,
            angle=angle,
            layer=2 if bottom else 1,
            role=role,
            fit=fit,
            pads=pads,
        )


def build(profile=PROFILE, *, revision=None, schema=None):
    """建立完整的元件针网，原理图与 PCB 使用同一份有序的物理脚表。"""
    if profile not in PROJECT_NAMES:
        raise Conflict("PROFILE_CONSTRAINT", "未知的核心板模板。")
    if revision is None:
        revision = 2 if profile == CLASSIC else 1
    if type(revision) is not int or revision not in ((1, 2) if profile == CLASSIC else (1,)):
        raise Conflict("PROFILE_REVISION", "未支持的模板修订。")
    # 版本 3 在 Mini / Plus 上补齐原理图归属和器件通道，不改变既有版图。
    # 经典版 R02 在 schema=2 时已有此能力，保留该版文件和摘要。
    if schema is None:
        schema = 2 if profile == CLASSIC else 3
    if type(schema) is not int or schema not in ((2,) if profile == CLASSIC else (2, 3)):
        raise Conflict("PROFILE_SCHEMA", "未支持的工程格式。")
    mini = profile == MINI
    parts = []

    def add(ref, value, pkg, nets, x, y, angle, role, *, bottom=False, fit=True):
        if mini and ref in MINI_OMIT:
            return
        parts.append(placed_part(ref, value, pkg, nets, x, y, angle, role, bottom=bottom, fit=fit))

    if profile == CLASSIC:
        from .classic import populate

        populate(add, revision=revision)
        plan = assemble(profile, parts)
        if revision == 2:
            plan["revision"] = revision
        return plan

    add("U1", C8.name, "LQFP48", [ALIAS.get(pin, pin) for pin in C8.pins], 26.30, 10.39, 225, "主控")
    add("P1", "1x20", "HDR20-P2.54", P1, 25.53, 18.00, 0, "上排，USB 端为 1")
    add("P2", "1x20", "HDR20-P2.54", P2, 25.53, 2.78, 0, "下排，USB 端为 1")
    add("P3", "SWD", "HDR4-RA-P2.54", P3, 45.90, 10.39, 90, "弯针，朝右出线")
    add("P4", "IO TAP", "TP3-P2.54", P4, 30.60, 15.35, 90, "背面焊接点，非排针", bottom=True, fit=False)
    add(
        "J1",
        "USB4105-GF-A",
        "USB4105",
        "GND VBUS - CC1 PA11 PA12 PA11 PA12 CC2 - VBUS GND GND GND GND GND",
        0,
        10.39,
        0,
        "USB 2.0 FS，SBU1/2 空置，两只定位孔不镀铜",
    )
    add("U2", "ME6231A33M3G", "SOT23-LDO", "GND +3V3 +5V", 10.60, 12.98, 90, "3.3 V 稳压")
    add(
        "U3",
        "W25Q32JVSSIQ",
        "SOIC8-208",
        "PA4 PA6 +3V3 GND PA7 PA5 +3V3 +3V3",
        16.05,
        14.03,
        180,
        "SPI1 Flash 选装，WP 与 HOLD 上拉",
        bottom=True,
        fit=False,
    )
    add("SW1", "RESET", "SKRP", "NRST NRST GND GND", 15.35, 13.45, 0, "复位")
    add("SW2", "KEY", "SKRP", "+3V3 +3V3 KEY KEY", 40.80, 8.26, 0, "PA0 用户按键")
    add("SW3", "BOOT", "SKRP", "BOOT0 BOOT0 +3V3 +3V3", 15.35, 7.37, 0, "启动选择")
    add("D1", "BLUE", "LED0603", "GND LED_B", 41.7, 15.32, 180, "PB2 高电平点亮")
    add("D2", "RED", "LED0603", "GND LED_P", 41.7, 5.18, 180, "电源指示")
    add("D3", "BAT54C", "SOT23-CC", "+3V3 VB VBAT", 41.46, 12.53, 270, "后备电源双二极管")
    add("D4", "B5819WS", "D-SOD323", "+5V VBUS", 9.1, 15.855, 180, "USB 防倒灌")
    add("SB1", "OPEN", "SJ-OPEN", "VBUS +5V", 9.90, 15.65, 0, "D4 旁路，默认开路", bottom=True, fit=False)
    add("X1", "8MHz", "X3225", "PD0 GND PD1 GND", 34.85, 14.12, 0, "高速时钟")
    add("X2", "32.768kHz", "X3215", "PC14 PC15", 34.85, 9.78, 90, "低速时钟")
    add("FB1", "1k@100MHz", "FB0402", "+3V3 VDDA", 25.42, 11.74, 90, "模拟电源磁珠", bottom=True)

    def cap(n, value, net, x, y, angle=0, kind="0402", bottom=False, fit=True):
        """按真实去耦位置定编号，调整供电去路时同步检查 GND 回路。"""
        add(
            "C" + str(n),
            value,
            "C" + kind,
            [net, "GND"],
            x,
            y,
            angle,
            "晶振负载，需实测" if n in (3, 4, 5, 6) else "滤波 / 去耦",
            bottom=bottom,
            fit=fit,
        )

    cap(1, "100n", "VBAT", 33.32, 10.80, 0, bottom=True)
    cap(2, "100n", "NRST", 18.98, 14.35, 270)
    cap(3, "10p", "PD0", 34.25, 12.15, 0)
    cap(5, "10p", "PD1", 35.9, 15.99, 180)
    cap(4, "1.5p", "PC14", 33.02, 8.52, 270)
    cap(6, "1.5p", "PC15", 33.53, 10.53, 270)
    cap(7, "100n", "+3V3", 19.89, 11.97, 90)
    cap(8, "100n", "+3V3", 24.90, 4.46, 180)
    cap(9, "100n", "+3V3", 32.25, 8.23, 270)
    cap(10, "100n", "VDDA", 27.96, 12.24, 0, bottom=True)
    cap(11, "10u", "+5V", 8.93, 13.11, 90, "0603", True)
    cap(12, "10u", "+3V3", 12.25, 15.72, 0, "0603")
    cap(13, "100n", "+3V3", 11.26, 15.44, 270, "0402", True, False)
    cap(14, "1u", "VDDA", 26.42, 11.74, 270, bottom=True)
    cap(15, "4.7u", "+3V3", 22.80, 13.12 if mini else 12.34, 180, "0603", True)

    def res(n, value, nets, x, y, angle=0, *, bottom=False, fit=True):
        add(
            "R" + str(n),
            value,
            "R0402",
            nets,
            x,
            y,
            angle,
            (
                "GPIO 连接",
                "蓝灯限流",
                "复位上拉",
                "启动下拉",
                "按键限流",
                "电源灯限流",
                "BOOT1 下拉",
                "USB FS 上拉",
                "CC1 下拉",
                "CC2 下拉",
                "Flash 片选上拉",
            )[n],
            bottom=bottom,
            fit=fit,
        )

    res(1, "1.5k", "PB2 LED_B", 39.30, 15.32)
    res(2, "10k", "+3V3 NRST", 18.86, 12.59, 90, fit=False)
    res(3, "10k", "BOOT0 GND", 18.98, 7.32, 270)
    res(4, "330R", "PA0 KEY", 37.58, 7.08, 270)
    res(5, "5.1k", "+3V3 LED_P", 39.3, 5.18, 0)
    if mini:
        # 去掉 PB2 指示灯后，BOOT1 下拉直接靠近 MCU 的引出孔，避免保留通往旧灯位的支路。
        res(6, "10k", "PB2 GND", 25.40, 13.40, 180, bottom=True)
    else:
        res(6, "10k", "PB2 GND", 38.80, 13.63, 270)
    res(7, "1.5k", "PA12 +3V3", 9.80, 8.75, 270)
    res(8, "5.1k", "CC1 GND", 8.46, 12.13, 90)
    res(9, "5.1k", "CC2 GND", 8.55, 7.65, 270)
    res(10, "10k", "PA4 +3V3", 20.92, 15.44, 270, bottom=True, fit=False)

    plan = assemble(profile, parts)
    plan["schema"] = schema
    return plan


def assemble(profile, parts):
    """元件的针脚表同时驱动原理图、PCB 与独立回读对照。"""
    width, height = board_size(profile)
    nets = defaultdict(list)
    for part in parts:
        for pad in part["pads"]:
            if pad["net"]:
                nets[pad["net"]].append(f"{part['ref']}.{pad['pad']}")
    board = dict(width_mm=width, height_mm=height, parts=parts, nets=dict(sorted(nets.items())))
    return dict(schema=2, profile=profile, target=C8.name, package=C8.package, board=board)


def port_map(plan):
    """双向核对 37 路，防止同名丝印、重复 IO 或漏脚冒充全引出。"""
    if plan["profile"] == AUTO:
        from .flex import ports
        return ports(plan)
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    pins = {p["net"]: p["pad"] for p in parts["U1"]["pads"]}
    conditions = CONDITIONS.copy()
    if plan["profile"] in (MINI, CLASSIC):
        for signal in ("PA0", "PA4", "PA5", "PA6", "PA7"):
            conditions.pop(signal)
        conditions["PB2"] = "BOOT1 默认由 R6 下拉，复位采样时不得误拉高"
    if plan["profile"] == CLASSIC:
        conditions["PB2"] = "BOOT1 经 R6 接 JP1，复位采样时避免外部驱动"
        conditions["PC13"] = "板载灯低电平点亮，限制灌电流，遵守 DS5319 备份域限制"
    pins_expected = {f"P{bank}{i}" for bank in "AB" for i in range(16)}
    pins_expected.update(("PC13", "PC14", "PC15", "PD0", "PD1"))
    ports = {}
    for ref, expected in zip(("P1", "P2", "P3", "P4"), headers(plan["profile"]), strict=True):
        for pad, net in zip(parts[ref]["pads"], expected, strict=True):
            if net != pad["net"]:
                raise Conflict("HEADER_ORDER", f"{ref}.{pad['pad']} 引脚顺序错误")
            if net in pins_expected:
                if net in ports or pins.get(net) != C8.pads().get(
                    {"PD0": "OSC_IN", "PD1": "OSC_OUT"}.get(net, net)
                ):
                    raise Conflict("PIN_MAPPING", f"{net} 漏接、复用错误或脚号错误")
                ports[net] = dict(
                    gpio=net,
                    mcu=pins[net],
                    port=ref,
                    number=pad["pad"],
                    note=conditions.get(net, "普通引出，查复用表"),
                )
    if ports.keys() != pins_expected:
        raise Conflict("GPIO_MISSING", "必须覆盖 37 个 GPIO")
    return sorted(ports.values(), key=lambda r: r["mcu"])


def fingerprint(plan):
    """固定尺寸模板的铜线只对完全一致的焊盘和连接关系有效。"""
    board = plan["board"]
    return uid(plan["profile"], (board["width_mm"], board["height_mm"]), board["parts"])
