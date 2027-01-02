"""Classic R02 的双封装参数化装配。板框单位为毫米，顶视 USB 向左，SWD 朝右。

左右端插座以板边定位。排针孔距固定，按板高以整格调整排距。主控及去耦、
双晶体一起移动，不能用板框缩放比例改变任何封装、线宽、孔或间距。
"""

from ..chips import C8 as C8, R8, Conflict, chip
from . import classic
from .constraints import HEADER_INSET, NOMINAL as NOMINAL, STEP, limits
from .design import ALIAS, AUTO, CLASSIC, CONDITIONS, assemble, headers, placed_part

# R8 上下两排由左至右。PC0..5 向上，PC6..12、PD2 向下，避免新引脚绕过芯片。
UPPER = [
    "GND",
    "GND",
    "+3V3",
    "NRST",
    "PB11",
    "PB10",
    "PB1",
    "PB0",
    "PC5",
    "PC4",
    "PA7",
    "PA6",
    "PA5",
    "PA4",
    "PA3",
    "PA2",
    "PA1",
    "PA0",
    "PC3",
    "PC2",
    "PC1",
    "PC0",
    "PC15",
    "PC14",
    "PC13",
    "VB",
    "+3V3",
    "GND",
]
LOWER = [
    "PB12",
    "PB13",
    "PB14",
    "PB15",
    "PC6",
    "PC7",
    "PC8",
    "PC9",
    "PA8",
    "PA9",
    "PA10",
    "PA11",
    "PA12",
    "PA15",
    "PC10",
    "PC11",
    "PC12",
    "PD2",
    "PB3",
    "PB4",
    "PB5",
    "PB6",
    "PB7",
    "PB8",
    "PB9",
    "+5V",
    "GND",
    "+3V3",
]


def connector_nets(cpu):
    """从右端方盘起编号。两款保持独立的调试端与背面 PB2、PD1、PD0 焊点。"""
    p1, p2, p3, p4 = headers(CLASSIC)
    if cpu == R8:
        p1, p2 = UPPER[::-1], LOWER[::-1]
    return {"P1": p1, "P2": p2, "P3": p3, "P4": p4}


def build(cpu, size):
    """为两个真实料号分别排版，超出当前布线窗口时拒绝生成。"""
    w, h = map(float, size)
    spec = limits(cpu.name)
    width, wmax = spec["length_mm"]
    height, hmax = spec["height_mm"]
    if not (width <= w <= wmax and height <= h <= hmax):
        raise Conflict(
            "CLASSIC_SIZE",
            f"{cpu.name} 当前板长 {width:g}～{wmax:g} mm，"
            f"板高 {height:g}～{hmax:g} mm。请保留排针、装配及布线空间。",
            limits=spec, actual_mm=[w, h],
        )
    large = cpu == R8
    mid = round(h / 2, 6)
    mx = round(w / 2 - (0.83 if large else 0.87), 6)
    separation = round(int((h - HEADER_INSET + 1e-7) / STEP) * STEP, 2)
    ports_by_ref = connector_nets(cpu)
    parts = []
    alias = {**ALIAS, "VDD_4": "+3V3", "VSS_4": "GND"}

    # R8 的贴片区以芯片为原点。在 64 脚封装外侧留出第四组 VDD/VSS 的去耦位置。
    local = {
        "C7": (-8.14, 1.58),
        "C8": (-1.42, -8.30),
        "C9": (7.88, -2.22),
        "C16": (-2.6, 7.48),
        "C15": (5.68, -1.52),
        "FB1": (0.75, 2.8),
        "C14": (1.75, 2.8),
        "C10": (2.75, 2.8),
        "C2": (4.18, 4.55),
        "R3": (4.67, -3.58),
        "R6": (-6.6, 5.2),
        "P4": (1.58, 8.68),
    }

    def place(ref, value, pkg, nets, x, y, angle, role, *, bottom=False, fit=True):
        # 左端供电、右端调试各自锁相对距离。中部器件跟随 MCU，排针不改变针序。
        if ref == "U1":
            x, y = mx, mid
            value, pkg = cpu.name, cpu.package
            nets = [alias.get(pin, pin) for pin in cpu.pins]
        elif ref in ("P1", "P2"):
            nets = ports_by_ref[ref]
            value, pkg = f"1x{len(nets)}", f"HDR{len(nets)}-P2.54"
            x, y = w / 2, mid + (1 if ref == "P1" else -1) * separation / 2
        elif ref in ("J1", "JP1", "SW1", "U2", "D4", "C11", "C12", "R7", "R8", "R9"):
            y += mid - 11.43
            # C8 六格排距时，为 PB12..15、PA8..10 腾出同层扇出带。
            if ref == "SW1" and separation == 15.24:
                y += 0.45
        elif ref in ("D1", "D2", "R1", "R5", "P3", "D3"):
            x, y = w - (53.34 - x), y + mid - 11.43
        elif large and ref in local:
            dx, dy = local[ref]
            x, y = mx + dx, mid + dy
        else:
            # 两种封装的第 1..7 脚功能相同。晶体和负载随引脚 5/6 的真实差量平移。
            x, y = x + mx - 25.8, y + mid - 11.43
            if large:
                x, y = x + 1.767767, y + 0.3535534
        parts.append(
            placed_part(ref, value, pkg, nets, round(x, 7), round(y, 7), angle, role, bottom=bottom, fit=fit)
        )

    classic.populate(place, revision=2)
    if large:
        place("C16", "100n", "C0402", "+3V3 GND", 0, 0, 270, "VDD_4 / VSS_4 去耦", bottom=True)
    # 原理图两格一行，独立于 PCB 的 2.54 mm 实体针距。固定模板仍用原有符号。
    for part in parts:
        if part["ref"] in ("U1", "P1", "P2", "P3", "P4", "JP1", "SW1"):
            part["symbol_pitch"] = 10
    plan = assemble(AUTO, parts)
    plan.update(target=cpu.name, package=cpu.package, revision=2, schema=3)
    plan["board"].update(width_mm=w, height_mm=h, row_pitch_mm=separation, routed=True)
    ports(plan)
    return plan


def ports(plan):
    """按物理脚号逐项查 MCU 与端子，两端网络、计数和复用限制缺一不可。"""
    cpu = chip(plan["target"])
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    expected = {f"P{bank}{i}" for bank in "AB" for i in range(16)}
    expected.update(f"PC{i}" for i in range(0 if cpu == R8 else 13, 16))
    expected.update(("PD0", "PD1"))
    if cpu == R8:
        expected.add("PD2")
    conditions = {k: v for k, v in CONDITIONS.items() if k not in {"PA0", "PA4", "PA5", "PA6", "PA7"}}
    conditions.update(
        PB2="BOOT1 经 R6 接 JP1，复位采样时避免外部驱动", PC13="板载灯低电平点亮，注意备份域驱动限制"
    )
    rows = {}
    for ref, ordered in connector_nets(cpu).items():
        pads = parts[ref]["pads"]
        if [p["net"] for p in pads] != ordered:
            raise Conflict("HEADER_ORDER", f"{ref} 排针顺序与目标针表不一致。")
        for pad in pads:
            n = pad["net"]
            if n not in expected:
                continue
            index = cpu.pads()[{"PD0": "OSC_IN", "PD1": "OSC_OUT"}.get(n, n)]
            if n in rows or parts["U1"]["pads"][index - 1]["net"] != n:
                raise Conflict("PIN_MAPPING", f"{n} 存在错脚或重复引出。")
            rows[n] = {
                "gpio": n,
                "mcu": index,
                "port": ref,
                "number": pad["pad"],
                "note": conditions.get(n, "普通引出，按数据手册选择复用功能"),
            }
    if rows.keys() != expected:
        raise Conflict("GPIO_MISSING", "存在未引出的 GPIO。", missing=sorted(expected - rows.keys()))
    return sorted(rows.values(), key=lambda row: row["mcu"])
