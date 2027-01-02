"""按数据手册的引脚顺序和模板封装，求出一个可检查的双层板初始摆位。

顶视图左下角为 (0, 0)，X 向右，Y 向上，长度为 mm，旋转为逆时针度。
矩形包络只用于早期摆位冲突筛查，未替代实际选型后的封装、走线和 DRC 检查。
"""

import re

from .chips import Chip, Conflict, chip

EDGE = 0.5  # 元件包络到板边
GAP = 0.35  # 两元件包络的轴向最小间隔
PITCH = 2.54
PIN1_LEFT = 0
PIN1_TOP = 270


def dimensions(text: str) -> tuple[float, float]:
    """板框输入采用宽 x 高，限制小数位，避免 NaN、无穷大与单位误读。"""
    number = r"[0-9]{1,3}(?:\.[0-9]{1,3})?"
    if not isinstance(text, str) or not re.fullmatch(rf"{number}[xX×]{number}", text):
        raise Conflict("BOARD_SIZE", "板框应写成毫米数，例如 25x40，最多三位小数。")
    width, height = (float(s) for s in re.split("[xX×]", text))
    if min(width, height) <= 0 or max(width, height) > 200:
        raise Conflict("BOARD_SIZE", "本模板宽、高应大于 0 且不超过 200 mm。")
    return width, height


def rotated(x, y, angle):
    """仅作整直角旋转，避免三角函数给焊盘中心引入取整噪声。"""
    return {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}[angle]


def pad(n, x, y, w, h, net, drill=0.0):
    return {"pad": n, "x": round(x, 5), "y": round(y, 5),
            "w": w, "h": h, "net": net, "drill": drill}


def item(ref, value, package, center, size, angle, pads, role, anchor=None):
    """合并成下游绘图和核对共用的板级绝对坐标。"""
    x, y = center
    w, h = size
    return {"ref": ref, "value": value, "package": package, "role": role, "anchor": anchor,
            "x": round(x, 5), "y": round(y, 5), "w": round(w, 5), "h": round(h, 5),
            "angle": angle, "pads": pads}


def mcu(part: Chip, plan, center):
    """按 DS5319 图 52、56 排列 LQFP，1 脚在左侧最上方，每边间距 0.50 mm。"""
    side = len(part.pins) // 4
    span = part.land_span_mm
    radius = (span - 1.20) / 2
    x, y = center
    pads = []
    for pin in plan["pins"]:
        edge, index = divmod(pin["pad"] - 1, side)
        # 从左边开始，依次为下、右、上边。四边的切向排列保持逆时针。
        dx, dy = rotated(-radius, ((side - 1) / 2 - index) * 0.50, 90 * edge)
        w, h = (1.20, 0.30) if edge % 2 == 0 else (0.30, 1.20)
        pads.append(pad(pin["pad"], x + dx, y + dy, w, h, pin["net"]))
    return item("U1", part.name, part.package, center, (span, span), 0, pads, "主控")


def header(ref, nets, center, angle, role):
    """单排 2.54 mm 直插排针，1 脚为方盘，孔径和盘径需和最终物料复查。"""
    length = len(nets) * PITCH
    size = (length, PITCH) if angle == PIN1_LEFT else (PITCH, length)
    x, y = center
    pads = []
    for n, net in enumerate(nets, 1):
        dx, dy = rotated((n - (len(nets) + 1) / 2) * PITCH, 0, angle)
        pads.append(pad(n, x + dx, y + dy, 1.7, 1.7, net, 1.0))
    return item(ref, f"1x{len(nets)}", f"HDR1x{len(nets)}-P2.54", center, size, angle, pads, role)


def overlap(a, b):
    """满足任一轴向分离即可通过。比较时只消除浮点舍入误差。"""
    return all(abs(a[axis] - b[axis]) + 1e-8 < (a[dim] + b[dim]) / 2 + GAP
               for axis, dim in (("x", "w"), ("y", "h")))


def blocked(part, placed, size):
    """给出第一个越界或冲突对象，保留位号便于定位。"""
    for axis, dim, length in (("x", "w", size[0]), ("y", "h", size[1])):
        guard = part[dim] / 2 + EDGE
        if part[axis] < guard - 1e-8 or part[axis] > length - guard + 1e-8:
            return f"板边 {axis.upper()}"
    return next((p["ref"] for p in placed if overlap(part, p)), None)


def passives(part: Chip):
    """使用稳定的功能位号，切换封装只增加或删除 C4，其他电容不连带改号。"""
    for n in range(1, 5):
        if f"VDD_{n}" in part.pins:
            yield f"C{n}", "100nF", f"VDD_{n}", "数字去耦"
    yield "C5", "4.7uF", "VDD_3", "数字电源储能"
    yield "C6", "10nF", "VDDA", "模拟去耦"
    yield "C7", "1uF", "VDDA", "模拟去耦"
    yield "C8", "100nF", "VBAT", "备用电源去耦"
    yield "C9", "100nF", "NRST", "复位滤波"
    yield "R1", "10k", "BOOT0", "启动下拉"
    yield "R2", "10k", "PB2", "启动下拉"


def near_pin(spec, part, cpu, placed, size):
    """在目标引脚外侧按局部坐标搜索，先选近脚、再选短的参考地跨距。

    只比较焊盘中心的几何距离。地脚位置不能证明铺铜后存在通路。
    """
    ref, value, signal, role = spec
    number = part.pads()[signal]
    pin = cpu["pads"][number - 1]
    face = (number - 1) // (len(part.pins) // 4)
    peers = {"VDDA": "VSSA", **{f"VDD_{i}": f"VSS_{i}" for i in range(1, 5)}}
    grounds = [p for p in cpu["pads"] if p["net"] == "GND"]
    if signal in peers:
        grounds = [cpu["pads"][part.pads()[peers[signal]] - 1]]
    best = None
    # 与主芯片同面，候选中心按沿边移动与离开边缘两种方向组合。
    for row in range(4):
        for step in range(-12, 13):
            for turn in (90, 270, 0, 180):
                angle = (face * 90 + turn) % 360
                w, h = (2.6, 1.2) if angle % 180 == 0 else (1.2, 2.6)
                outward = 0.6 + GAP + (w if face % 2 == 0 else h) / 2 + 1.65 * row
                dx, dy = rotated(-outward, step * 0.5, face * 90)
                x, y = pin["x"] + dx, pin["y"] + dy
                px, py = rotated(-0.8, 0, angle)
                pw, ph = (0.90, 1.0) if angle % 180 == 0 else (1.0, 0.90)
                pair = [pad(1, x + px, y + py, pw, ph, pin["net"]),
                        pad(2, x - px, y - py, pw, ph, "GND")]
                test = item(ref, value, ref[0] + "0603", (x, y), (w, h), angle, pair, role, signal)
                if blocked(test, placed, size):
                    continue
                drive = (x + px - pin["x"]) ** 2 + (y + py - pin["y"]) ** 2
                back = min((x - px - g["x"]) ** 2 + (y - py - g["y"]) ** 2 for g in grounds)
                cost = round(drive + 0.4 * back, 8)
                if best is None or cost < best[0]:
                    best = cost, test
    if best is None:
        raise Conflict("NO_LOCAL_SPACE", f"{ref} 在 U1.{number} 附近没有可用位置，请放大板框或调整约束。",
                       ref=ref, anchor=signal, pad=number)
    return best[1]


def connectors(plan, size, config):
    """按实际板边与针数布置，水平针 1 在左，竖直针 1 在上。偏移与针序互不耦合。"""
    from .configuration import POWER, SWD

    w, h = size
    inset = PITCH / 2 + 1.0
    groups = [
        ("J1", "power", "bottom", POWER[config.get("power", {}).get("order", "vcc-gnd")], "外部稳压电源输入"),
        ("J2", "swd", "right", SWD[config.get("swd", {}).get("mode", "swd5")], "SWD / 目标电压参考"),
    ]
    if plan["io"]:
        groups.append(("J3", "gpio", "top", [*plan["io"], "GND"], "信号引出"))
    for ref, key, default, nets, role in groups:
        opts = config.get(key, {})
        edge, offset = opts.get("edge", default), opts.get("offset_mm", 0)
        if edge in ("bottom", "top"):
            center = (w / 2 + offset, inset if edge == "bottom" else h - inset)
            angle = PIN1_LEFT
        else:
            center = (inset if edge == "left" else w - inset, h / 2 + offset)
            angle = PIN1_TOP
        obj = header(ref, nets, center, angle, role)
        if edge != default:
            obj["edge"] = edge
        yield obj


def layout(plan: dict, size: tuple[float, float], *, config=None, values=None) -> dict:
    """将迁移结果转换为器件、封装、网表和预布局。失败时不产生候选工程。"""
    part = chip(plan["target"])
    width, height = size
    half = (width / 2, height / 2)
    cpu = mcu(part, plan, half)
    fixed = [cpu, *connectors(plan, size, config or {})]
    placed = []
    for obj in fixed:
        other = blocked(obj, placed, size)
        if other:
            center = [obj["x"], obj["y"]]
            clearance = EDGE if other.startswith("板边") else GAP
            raise Conflict("FIXED_OVERLAP",
                           f"{obj['ref']} 中心 ({center[0]:g}, {center[1]:g}) mm 与 {other} 的间隔不足 "
                           f"{clearance:g} mm，请调整板框、板边或接口偏移。",
                           ref=obj["ref"], other=other, center_mm=center, gap_mm=clearance, size_mm=size)
        placed.append(obj)
    for spec in passives(part):
        component = near_pin(spec, part, cpu, placed, size)
        if values and component["ref"] in values:
            component["value"] = values[component["ref"]]
        placed.append(component)
    nets = {}
    for obj in placed:
        for p in obj["pads"]:
            if p["net"]:
                nets.setdefault(p["net"], []).append(f"{obj['ref']}.{p['pad']}")
    before = {s[0] for s in passives(chip(plan["source"]))}
    now = {s[0] for s in passives(part)}
    return {"width_mm": width, "height_mm": height, "edge_mm": EDGE, "gap_mm": GAP,
            "parts": placed, "nets": nets, "added": sorted(now - before),
            "removed": sorted(before - now), "routed": False}
