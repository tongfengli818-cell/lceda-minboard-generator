"""默认双层核心板的约束布线。坐标均为顶视图毫米，底层只跨越上侧引脚排。"""

import json
from math import hypot, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from .chips import Conflict, chip
from .layout import blocked, item, pad, rotated
from .migrate import example, migrate


def arrange(plan):
    """只接受默认目标针网。保留接口顺序和孔位，给去耦和 UART 过孔留通道。"""
    b = plan["board"]
    cpu = chip(plan["target"])
    default = migrate(example(cpu), cpu)
    if ((b["width_mm"], b["height_mm"]) != (25 if len(cpu.pins) == 48 else 30, 40)
            or plan["pins"] != default["pins"] or plan["io"] != default["io"]):
        raise Conflict("ROUTE_SCOPE", "自动布线仅支持默认 UART 针网的 C8 25x40 或 R8 30x40。")
    parts = b["parts"]
    placed = []
    for i, part in enumerate(parts):
        ref = part["ref"]
        if ref[0] in "CR":
            # 左侧复位、模拟供电和备用供电各自直出，右侧避开 SWDIO。
            pin = parts[0]["pads"][cpu.pads()[part["anchor"]] - 1]
            offsets = {"C6": (-1.65, -0.3, 270), "C7": (-3.3, -0.3, 270),
                       "C9": (-1.65, 0.3, 90), "C8": (-1.65, 0.4, 90),
                       "C2": (1.65, 0, 90), "C5": (-0.3, 3.65, 0),
                       "R1": (0.83, 1.63, 90), "R2": (-1, -1.8, 270)}
            if ref in offsets:
                dx, dy, angle = offsets[ref]
                x, y = pin["x"] + dx, pin["y"] + dy
                a, c = rotated(-0.8, 0, angle)
                w, h = (1.0, 0.9) if angle else (0.9, 1.0)
                pair = [pad(1, x, y, w, h, pin["net"]), pad(2, x-2*a, y-2*c, w, h, "GND")]
                part = item(ref, part["value"], part["package"], (x-a, y-c),
                            (1.2, 2.6) if angle else (2.6, 1.2), angle, pair, part["role"], part["anchor"])
                parts[i] = part
        other = blocked(part, placed, (b["width_mm"], b["height_mm"]))
        if other:
            raise Conflict("ROUTE_SPACE", f"{ref} 与 {other} 的布线空间不足。")
        part["solid"] = True
        placed.append(part)
    b["routed"] = True


def copper(plan):
    """从端点求每条支路，禁止斜率漂移、缺网、跨网。电源主干加宽，近脚段收窄。"""
    if "routing_grid" in plan:
        from .core_route import replay
        return replay(plan, plan["routing_grid"])
    b = plan["board"]
    pads = {f"{part['ref']}.{p['pad']}": p for part in b["parts"] for p in part["pads"]}
    tracks, vias = [], []
    pins = chip(plan["target"]).pads()

    def xy(key):
        if isinstance(key, str):
            p = pads[key]
            return p["x"], p["y"]
        return key

    def line(net, *points, width=0.2, layer=1):
        path = []
        for point in points:
            if isinstance(point, str) and pads[point]["net"] != net:
                raise Conflict("ROUTE_NET", f"{point} 与 {net} 不符。")
            pos = tuple(round(v, 5) for v in xy(point))
            if path and path[-1] == pos:
                continue
            if path:
                dx, dy = (abs(a-c) for a, c in zip(path[-1], pos))
                if min(dx, dy) and abs(dx-dy) > 1e-6:
                    raise Conflict("ROUTE_ANGLE", f"{net} 存在非 45° 转角 {path[-1]} {pos}")
            path.append(pos)
        tracks.append((net, layer, width, path))

    def via(x, y, net="GND"):
        vias.append((net, round(x, 5), round(y, 5), 0.3, 0.6))
        return x, y

    power = "VCC3V3"
    # 贴片端的小偏移由 45° 段吸收，细间距引脚先沿法向直出。
    for part in b["parts"]:
        ref = part["ref"]
        if ref[0] not in "CR" or ref in ("C5", "C7"):
            continue
        u = f'U1.{pins[part["anchor"]]}'
        x, y = xy(u)
        a, c = xy(ref+".1")
        d = min(abs(x-a), abs(y-c))
        elbow = (a + (d if x > a else -d), c + (d if y > c else -d))
        line(pads[u]["net"], u, elbow, ref+".1", width=0.25 if ref[0] == "C" else 0.2)

    line(power, "C3.1", "C5.1", width=0.4)
    line(power, "C6.1", "C7.1", width=0.4)
    # J1 在底边分流，左支沿模拟区外缘上行，右支直达数字去耦。
    jx, jy = xy("J1.1")
    x1, y1 = xy("C1.1")
    line(power, "J1.1", (jx, 5), (x1, 5+x1-jx), "C1.1", width=0.5)
    x7, y7 = xy("C7.1")
    x8, y8 = xy("C8.1")
    x3, y3 = xy("C3.1")
    rail = x7-1.5
    line(power, (jx, 5), (rail, 5+jx-rail), (rail, y8-1), (rail+1, y8), "C8.1", width=0.45)
    line(power, "C8.1", (x8+1, y8+1), (x8+1, y3-0.65), (x8+1.65, y3), "C3.1", width=0.4)
    line(power, (rail, y7), "C7.1", width=0.4)
    if "C4.1" in pads:
        x4, y4 = xy("C4.1")
        line(power, (x4-1, 6+jx-x4), (x4, 7+jx-x4), "C4.1", width=0.4)

    # 芯片下的供电横干在 UART 换层处从上方通过，调试口仅作电压参考。
    right, high = xy(f'U1.{pins["VDD_2"]}')
    left, _ = xy("U1.1")
    line(power, "U1.1", (left+0.85, high), width=0.25)
    line(power, (left+0.85, high), (left+1.65, high-0.8),
         (right-3, high-0.8), (right-2.2, high), (right-0.95, high), width=0.35)
    line(power, (right-0.95, high), f'U1.{pins["VDD_2"]}', width=0.25)
    _, y2 = xy("C2.1")
    sx, sy = xy("J2.1")
    line(power, "C2.1", (sx-(sy-y2), y2), "J2.1", width=0.3)
    _, y = xy(f'U1.{pins["PA13"]}')
    _, dy = xy("J2.2")
    line("SWDIO", f'U1.{pins["PA13"]}', (sx-1.5-abs(dy-y), y), (sx-1.5, dy), "J2.2")
    x, top = xy(f'U1.{pins["PA14"]}')
    clk_x = x
    _, clk = xy("J2.4")
    lane = max(top+1.35, sy+1.6)
    outer = sx+1.55
    line("SWCLK", f'U1.{pins["PA14"]}', (x, lane-0.7), (x+0.7, lane),
         (outer-0.9, lane), (outer, lane-0.9), (outer, clk+1.55), "J2.4")
    # 复位线走右下角两排引脚间的空隙。
    nr = f'U1.{pins["NRST"]}'
    _, ny = xy(nr)
    _, ry = xy("J2.5")
    corner = right + b["height_mm"] - top
    line("NRST", nr, (corner-ny, ny), (corner-ry, ry), "J2.5")

    # 两根 UART 在芯片内成排换层，越过上侧引脚后立即回顶层。
    tx = f'U1.{pins["PA9"]}'
    base = xy(tx)[1]+1
    for i, signal in enumerate(("PA9", "PA10")):
        key = f"U1.{pins[signal]}"
        net = pads[key]["net"]
        vx = xy("R1.1")[0]+1.03+i*0.85
        vy = top+1.55
        _, py = xy(key)
        low, upper = via(vx, base, net), via(vx, vy, net)
        line(net, key, (vx+base-py, py), low)
        line(net, low, upper, layer=2)
        target = f"J3.{i+1}"
        end, _ = xy(target)
        line(net, upper, (vx, vy+3.6+i*0.65), (end, vy+3.6+i*0.65+vx-end), target)

    # 就近接入底层实铜，孔环避开贴片焊盘。
    for ref in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9", "R1", "R2"):
        if ref+".2" in pads:
            x, y = xy(ref+".2")
            dx, dy = {"C1": (0,-1), "C2": (1,0), "C3": (0,1.05),
                      "C4": (0,-1), "C5": (0,1), "C6": (0,-1), "C7": (0,-1),
                      "C8": (-1,0), "C9": (-1,0), "R1": (0,1), "R2": (0,-1)}[ref]
            via(x+dx, y+dy)
    for p in b["parts"][0]["pads"]:
        if p["net"] == "GND":
            x, y = p["x"], p["y"]
            # 0.5 mm 脚距的 VSS/VSSA 夹在异网盘之间。实铜轮廓在盘端收窄，
            # 只在这些密脚处补一条直出短线，避免回流依赖重铺后的铜颈。
            if p["w"] > p["h"]:
                vx = x+1.3 if x == left else x-1.2
                elbow = (vx-0.3 if x == left else vx+0.3, y)
                ground = via(vx, y-0.3)
            elif y < 20:
                elbow = (x, y+0.75)
                ground = via(x-0.5, y+1.25)
            else:
                elbow = (x, y-0.85)
                ground = via(x+0.3, y-1.15)
            line("GND", f'U1.{p["pad"]}', elbow, ground, width=0.25)
    # 两排 UART 换层处各补一颗近地孔，缩短参考面转换路径。
    via(xy("R1.1")[0]+0.03, base)
    via(clk_x+1.4, top+0.5)
    # 原生 DRC 可能允许同网盘中孔，另核孔环与全部焊盘的真实间隙。
    for _, x, y, _, diameter in vias:
        for key, p in pads.items():
            dx = max(0, abs(x-p["x"])-p["w"]/2)
            dy = max(0, abs(y-p["y"])-p["h"]/2)
            if hypot(dx, dy) < diameter/2 + 0.17:
                raise Conflict("ROUTE_VIA", f"过孔与 {key} 太近。", x=x, y=y)
    return {"tracks": tracks, "vias": vias, "filled": plan.get("filled", {})}



def check_fill(filled):
    """只接收两层非空原生轮廓。这里不判断连通性，仍须经过客户端重开与重铺。"""
    if (set(filled) != {"1", "2"} or not all(
        isinstance(regions, list) and regions and all(
            isinstance(region, list) and region and all(
                isinstance(path, list) and len(path) >= 5 and all(
                    (type(v) in (int, float) and isfinite(v)) or v in ("L", "ARC", "R")
                    for v in path) for path in region) for region in regions)
            for regions in filled.values())):
        raise Conflict("ROUTE_FILL", "未取得完整的双层地铜轮廓。")


def build_fill(plan, exe):
    """在全新离线工程中重铺，只取 POURED 坐标，丢弃客户端其余改写。"""
    from .eprj import export, identity
    from .readback import inspect_copy

    with TemporaryDirectory(prefix="minboard-pour-") as tmp:
        folder = Path(tmp) / "copy"
        folder.mkdir()
        index = export(folder, plan)
        expected = dict(identity(plan), name=index.stem, parts=len(plan["board"]["parts"]),
                        routed=True, buildCopper=True)
        if "routing_grid" in plan:
            expected["traceOpens"] = True
        try:
            after = inspect_copy(exe, index, expected)["after"]
            if (after.get("saved") is not True or after["state"] != "passed"
                    or after["count"] != 0 or after["rats"] != 0 or after["violations"]):
                raise Conflict("ROUTE_DRC", "原生重铺未通过或未保存，不输出工程。", result=after)
            plan["filled"] = read_fill(index, expected["pcb"])
        except Conflict:
            raise
        except (ValueError, LookupError, TypeError, AttributeError) as exc:
            raise Conflict("ROUTE_FILL", "无法解析原生重铺结果。") from exc


def read_fill(index, pcb_id):
    """按目标文档编号读取原生双层 GND 轮廓，不沿用临时工程的规则或其他改动。"""
    layers, filled = {}, {}
    # 客户端保存的末条记录可能省略终止符。只取本次 PCB 的地铜，不导入规则。
    file = index.parent / "pcb/Layout.epcb2"
    active = False
    for row in file.read_text(encoding="utf-8-sig").splitlines():
        header, body = row.rstrip("|").split("||", 1)
        h = json.loads(header)
        if h["type"] == "DOCHEAD":
            active = json.loads(body)["uuid"] == pcb_id
        elif active and h["type"] == "POUR":
            pour = json.loads(body)
            if pour["netName"] == "GND":
                layers[h["id"]] = str(pour["layerId"])
        elif active and h["type"] == "POURED":
            layer = layers[json.loads(h["id"])[1]]
            groups = json.loads(body)["pourFill"]
            if layer in filled or not all(g["fill"] and g["strokeWidth"] == 0 for g in groups):
                raise Conflict("ROUTE_FILL", "地铜数据重复或填充类型不符。")
            filled[layer] = [g["path"] for g in groups]
    check_fill(filled)
    return filled
