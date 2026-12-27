"""导出自包含的 C8 双排针核心板工程，原理图及 PCB 共用物理器件身份。"""

from ..chips import Conflict
from ..eprj import compact, device, identity, ids, project_index, write_stream
from .board import footprint, make_pcb
from .design import PROJECT_NAMES, build, port_map
from .sheet import make_sheet
from .symbols import net_symbol, symbol
from .template import verified_copper


def export(path, plan, copper):
    """只在不存在的目录中创建新工程，拒绝向已变化的焊盘套用历史走线。"""
    port_map(plan)
    if plan != build(plan["profile"]) or copper != verified_copper(plan):
        raise Conflict("COPPER_MISMATCH", "板框或器件已改变，拒绝复用当前布线。")
    who = identity(plan)
    name = PROJECT_NAMES[plan["profile"]]
    root = path / name
    root.mkdir(parents=True)
    packages, devs = {}, {}
    for p in plan["board"]["parts"]:
        packages.setdefault(p["package"], p)
        devs.setdefault(ids(p)["Device"], p)
    lib = [symbol(p) for p in packages.values()] + [footprint(p) for p in packages.values()]
    lib.extend(device(p) for p in devs.values())
    spec = [entry for tag in ("Power", "Ground", "Left", "Right") for entry in net_symbol(tag)]
    write_stream(root / "sch/Main/MCU.esch2", [*lib, *spec, make_sheet(plan, who)])
    write_stream(root / "pcb/Layout.epcb2", [*lib, make_pcb(plan, who, copper)])
    index = root / (name + ".eprj3")
    index.write_text(compact(project_index(name, who)), encoding="utf-8", newline="\n")
    return index
