"""导出自包含的 C8 双排针核心板工程，原理图及 PCB 共用物理器件身份。"""

from ..chips import Conflict
from ..eprj import (
    compact,
    device,
    identity,
    ids,
    project_index,
    schematic_config,
    write_stream,
)
from .board import footprint, make_pcb
from .design import build, has_board_link, port_map, project_name
from .sheet import sheet_and_channels
from .symbols import net_symbol, symbol
from .template import verified_copper


def export(path, plan, copper):
    """只在不存在的目录中创建新工程，拒绝向已变化的焊盘套用历史走线。"""
    port_map(plan)
    canonical = build(plan["profile"], revision=plan.get("revision", 1), schema=plan["schema"])
    if plan != canonical or copper != verified_copper(plan):
        raise Conflict("COPPER_MISMATCH", "板框或器件已改变，拒绝复用当前布线。")
    return write_project(path, plan, copper)


def write_project(path, plan, copper):
    """共用原生序列化。工作副本仅用于求实铜，正式导出还要走静态复算及原生验收。"""
    who = identity(plan)
    name = project_name(plan)
    root = path / name
    root.mkdir(parents=True)
    packages, devs = {}, {}
    for p in plan["board"]["parts"]:
        packages.setdefault(p["package"], p)
        devs.setdefault(ids(p)["Device"], p)
    lib = [symbol(p) for p in packages.values()] + [
        footprint(p, revision=plan.get("revision", 1)) for p in packages.values()
    ]
    lib.extend(device(p) for p in devs.values())
    spec = [entry for tag in ("Power", "Ground", "Left", "Right") for entry in net_symbol(tag)]
    sheet, channels = sheet_and_channels(plan, who)
    write_stream(root / "sch/Main/MCU.esch2", [*lib, *spec, sheet])
    if has_board_link(plan):
        (root / "sch/Main/Main.ecfg").write_text(schematic_config(who), encoding="utf-8", newline="\n")
    else:
        channels = None
    write_stream(root / "pcb/Layout.epcb2", [*lib, make_pcb(plan, who, copper, channels=channels)])
    index = root / (name + ".eprj3")
    index.write_text(compact(project_index(name, who)), encoding="utf-8", newline="\n")
    return index
