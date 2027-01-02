"""Classic 双层自动布线接口。输入固定词表和数值几何，搜索器不读取工程脚本或外部配置。"""

import itertools
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ..chips import Conflict
from .constraints import TRACK_MM
from .fanout import Fanout

POWER = {"VBUS", "+5V", "+3V3", "VDDA"}


def tasks(model):
    """从事先接通的物理子树生成连接任务；地网最后按真实铺铜合并。"""
    result = {}
    for net, keys in model.board["nets"].items():
        if net == "GND":
            continue
        groups = [model.groups.get(k, [k]) for k in keys if k not in model.groups or k == model.groups[k][0]]
        if len(groups) > 1:
            result[net] = groups
    return result


def obstacles(model):
    """将铜边按实际形状传入网格搜索，含底面、槽孔、晶体中央禁布区和 USB 的底层参考面。"""
    for p in model.pads.values():
        x, y, w, h = p["x"], p["y"], p["w"], p["h"]
        if p["shape"] == "ELLIPSE":
            yield p["net"], 4 if p["npth"] else 2, p["layer"], x, y, x, y, w / 2
        elif p["shape"] == "OVAL":
            delta = (w - h) / 2
            yield p["net"], 2, p["layer"], x - delta, y, x + delta, y, h / 2
        else:
            yield p["net"], 0, p["layer"], x, y, w, h, p["a"]
    # 让过孔避开排针分格丝印与塑壳。此处只限制孔位，允许信号线正常接入焊盘。
    for ref in ("P1", "P2"):
        pads = model.parts[ref]["pads"]
        yield "", 5, 3, pads[-1]["x"], pads[0]["y"], pads[0]["x"], pads[0]["y"], 1.60
    oscillator = model.parts["X2"]
    yield "", 0, 1, oscillator["x"], oscillator["y"], 1.5, 1.8, 0
    for i, (net, layer, width, path) in enumerate(model.tracks):
        for p, q in itertools.pairwise(path):
            yield net, 1, layer, *p, *q, width / 2
            if i < 2:
                yield "", 6, 2, *p, *q, width / 2
    # 这是寻路时的实铜预留带，不生成虚拟走线，也不新增 EDA 规则。
    for a, b in model.returns:
        yield "", 1, 2, *a, *b, 0.24
    for net, x, y, _, outer in model.vias:
        yield net, 3, 3, x, y, x, y, outer / 2


def request(model):
    """优先处理负载小的晶振支路、模拟供电、USB 及调试，其他网络按名字稳定排序。"""
    groups = tasks(model)
    order = ["PD0", "PD1", "PC14", "PC15", "VDDA", "VBAT", "PA11", "PA12", "VBUS", "+3V3", "PA13", "PA14"]
    nets = sorted(groups, key=lambda n: order.index(n) if n in order else len(order))
    if len(nets) > 64:
        raise Conflict("ROUTE_CAPACITY", "布线任务超过当前搜索器容量。")
    index = {net: i for i, net in enumerate(nets)}
    for net in nets:
        # 高频通道不轻易换层；主电源允许在局部就近打孔。
        weight = 2 if net in ("PD0", "PD1") else 1.3 if net in ("PA13", "PA14") else 0.72 if net in POWER else 1
        yield f"N {index[net]} {net} {int(net in POWER)} {weight}"
    for net, *shape in obstacles(model):
        yield f"B {index.get(net, -1)} " + " ".join(map(str, shape))
    for net, terminals in groups.items():
        for group in terminals:
            pts = [c for k in group for c in (*model.xy(k), model.pads[k]["layer"])]
            yield f"T {index[net]} {group[0]} " + " ".join(map(str, pts))


def bundles(model):
    """从实际管脚与排针恢复同向信号组。顺序翻转就断组，不按 PA 数字或预设通道排序。"""
    banks = {}
    for net, terminals in tasks(model).items():
        if net in POWER or len(terminals) != 2 or any(len(g) != 1 for g in terminals):
            continue
        a, b = sorted(g[0] for g in terminals)
        port = a.split(".")[0]
        if port not in ("P1", "P2") or not b.startswith("U1."):
            continue
        # 使用封装自身坐标识别芯片边。即使 MCU 旋转 45°，同一侧仍有一致的法向。
        p, u = model.pads[a], model.pads[b]
        x, y = u["dx"], u["dy"]
        normal, along = (x, y) if abs(x) > abs(y) else (y, x)
        side = (abs(x) > abs(y), normal > 0)
        banks.setdefault((port, side), []).append((p["x"], along, net))
    for key in sorted(banks):
        group, direction = [], 0
        for _, pos, net in sorted(banks[key]):
            if group:
                delta = pos - group[-1][0]
                if delta == 0 or delta * direction < 0:
                    if len(group) > 1:
                        yield [n for _, n in group]
                    group, direction = [], 0
                else:
                    direction = delta
            group.append((pos, net))
        if len(group) > 1:
            yield [n for _, n in group]


def solve(model: Fanout, seed, rounds=60, *, start=None, effort=1):
    """使用独立的 PowerShell 7 进程，求解未收敛时拒绝输出中间结果。"""
    groups = list(bundles(model)) if start is not None else ()
    return run_search(model.board, request(model), seed, rounds, start=start, groups=groups, effort=effort)


def run_search(b, rows, seed, rounds=60, *, start=None, groups=(), effort=1):
    """两类板共用受限接口。几何与针网由上游生成，求解器只能写入本轮临时路径。"""
    pwsh = shutil.which("pwsh")
    if not pwsh:
        raise Conflict("ROUTER_RUNTIME", "需要 PowerShell 7.2 或更新版本的 pwsh。")
    with TemporaryDirectory(prefix="classic-route-") as tmp:
        src, dest = Path(tmp) / "geometry.txt", Path(tmp) / "paths.txt"
        src.write_text("\n".join(rows), encoding="ascii")
        cmd = [
            pwsh,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(__file__).with_name("solve.ps1")),
            "-InputFile",
            str(src),
            "-OutputFile",
            str(dest),
            "-WidthMm",
            str(b["width_mm"]),
            "-HeightMm",
            str(b["height_mm"]),
            "-Seed",
            str(seed),
            "-Rounds",
            str(rounds),
        ]
        if start is not None:
            original = Path(tmp) / "start.txt"
            groups = ["@ " + " ".join(g) for g in groups]
            original.write_text("\n".join([*groups, *start]), encoding="ascii")
            cmd.extend(["-StartPaths", str(original), "-Effort", str(effort)])
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=180, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Conflict("ROUTE_TIMEOUT", "无法在限时内完成寻路。") from exc
        if proc.returncode or not dest.exists():
            detail = (proc.stderr or proc.stdout).decode(errors="replace")[-400:]
            raise Conflict("ROUTE_SEARCH", "搜索未得到无冲突路径。", detail=detail)
        return dest.read_text(encoding="utf-8-sig").splitlines()


def paths(model, rows):
    """将离散坐标还原到毫米，移除连续直线中间点，跨层只在相同 XY 处打通孔。"""
    for row in rows:
        net, *coords = row.split()
        layer, path = 0, []
        width = 0.25 if net in POWER else TRACK_MM
        for cell in coords:
            x, y, z = map(int, cell.split(","))
            p = (x / 20, y / 20)
            if layer and z != layer:
                if p != path[-1]:
                    raise Conflict("VIA_POSITION", "换层前后坐标不一致。")
                model.line(net, *path, layer=layer, width=width)
                model.via(net, *p)
                path = []
            path.append(p)
            layer = z
        model.line(net, *path, layer=layer, width=width)
    copper = {"tracks": model.tracks, "vias": model.vias}
    if model.revision >= 2:
        # 在补地孔之前收口，由同一算法回放，后续仍逐网检查铜边与连通。
        from .entries import refine

        refine(model, copper)
    return copper
