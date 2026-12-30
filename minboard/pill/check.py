"""只读核对刚生成的排针板原生工程。改板后应以编辑器实际网表和检查结果为准。"""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ..audit import attrs, design, ensure, match, one, stream
from .design import (
    AUTO,
    CLASSIC,
    MINI,
    POWER,
    PROFILE,
    build,
    has_board_link,
    port_map,
    project_name,
)
from .native import export, write_project
from .template import verified_copper

# 仓库早期发出的 Plus 版使用默认导线文字颜色。只识别完整的原版文件，
# 不能用忽略所有颜色差异的比对放过手工改动或只遗漏一条线的回归。
ORIGINAL_PLUS_SHEET = "2f5bdef422135d30cdf9b3dcc461ed921b953f19ab72d9ab160e6428d8f5f6b3"


def inspect_template(folder: Path, stored, *, return_geometry=False):
    """同时核查原生复合键和器件的真实脚号，避免把 NC、定位孔或网络标识算作 IO。"""
    measurements = {}
    if stored["profile"] == AUTO:
        from ..chips import chip
        from ..layout import dimensions
        from .dynamic import restore
        from .flex import build as arrange

        b = stored["board"]
        size = dimensions(f"{b['width_mm']}x{b['height_mm']}")
        plan = arrange(chip(stored["target"]), size)
        plan["routing"] = stored["routing"]
        ensure(plan == stored, "器件、针序或布局与指定型号和板框不符。")
        copper, measurements = restore(plan, plan["routing"])
    else:
        plan = build(stored["profile"], revision=stored.get("revision", 1), schema=stored["schema"])
        ensure(plan == stored, "C8 方案与内置模板不同。")
        copper = verified_copper(plan)
    profile = plan["profile"]
    # 统计与生成逻辑分离。空脚仅包括 SBU1/2，以及经典版 LDO 的第 4 脚。
    flags_expected, pads_expected, nc_expected = {
        MINI: ((41, 18), 177, 2),
        PROFILE: ((54, 23), 203, 2),
        CLASSIC: ((40, 17), 185, 3),
        AUTO: ((50, 23), 219, 3) if plan.get("package") == "LQFP64" else ((45, 20), 185, 3),
    }[profile]
    name = project_name(plan)
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    directory = folder / name
    index = directory / (name + ".eprj3")
    meta = json.loads(index.read_text(encoding="utf-8"))
    sch = stream(directory / "sch/Main/MCU.esch2")
    board = stream(directory / "pcb/Layout.epcb2")
    sheet = design(sch, one(meta["profile"]["sheets"], "原理图页"), "SCH_PAGE")
    pcb = design(board, one(meta["profile"]["pcbs"], "板图"), "PCB")
    sa, ba = attrs(sheet), attrs(pcb)
    original = (
        profile == PROFILE
        and sha256((directory / "sch/Main/MCU.esch2").read_bytes()).hexdigest() == ORIGINAL_PLUS_SHEET
    )
    wire_labels = [
        a for a in sheet["ATTR"].values() if a["key"] == "NET" and a["parentId"] in sheet["WIRE"]
    ]
    ensure(
        Counter(a["parentId"] for a in wire_labels) == Counter(sheet["WIRE"].keys()),
        "每段导线须保留唯一的所属网络。",
    )
    ensure(not any(a["key"] == "_NETLABEL_" for a in sheet["ATTR"].values()), "模板不应额外绘制网络文字。")
    ensure(
        all(a["value"] in plan["board"]["nets"] for a in wire_labels),
        "出现未定义或空网名。",
    )
    if not original:
        ensure(
            all(a["color"] == a["fillColor"] == "none" and not a["valueVisible"] for a in wire_labels),
            "导线重复显示网名，请保留电源和端口标识并隐藏线段网名。",
        )
    sids = {p["Designator"]: k for k, p in sa.items() if "Designator" in p}
    bids = {p["Designator"]: k for k, p in ba.items() if "Designator" in p}
    ensure(parts.keys() == sids.keys() == bids.keys(), "双端位号不符。")
    flags = Counter(p["Global Net Name"] for p in sa.values() if "Global Net Name" in p)
    ensure(
        set(flags) == POWER and (flags.total(), flags["GND"]) == flags_expected,
        "原生电源或 GND 标识缺失。",
    )
    ensure(
        sum(p.get("NO_CONNECT") == "yes" for p in sa.values()) == nc_expected,
        "原生无连接标记数量不符。",
    )
    if has_board_link(plan):
        # 独立按图页中的物理实例顺序检查，排除电源标识及网络端口。
        order = (sa[sid]["Designator"] for sid in sheet["COMPONENT"] if sid in sa and "Designator" in sa[sid])
        for index_no, ref in enumerate(order, 1):
            attrs_pcb = pcb["COMPONENT"][bids[ref]]["attrs"]
            ensure(attrs_pcb.get("Channel ID") == f"$1I{index_no}", f"{ref} 原理图与 PCB 通道号不符。")
    pads = holes = connected = 0
    for ref, part in parts.items():
        sid, bid = sids[ref], bids[ref]
        a, b = sa[sid], ba[bid]
        instance = pcb["COMPONENT"][bid]
        if has_board_link(plan):
            ensure(a["Name"] == b.get("Name", part["value"]), f"{ref} 的跨图示值不符。")
        ensure(
            a["Unique ID"] == instance["attrs"]["Unique ID"],
            f"{ref} 原理图与 PCB 身份不符。",
        )
        ensure(
            a["Device"] == b["Device"] and a["Footprint"] == b["Footprint"],
            f"{ref} 器件库身份不符。",
        )
        ensure(
            a.get("Add into BOM", "yes")
            == b.get("Add into BOM", "yes")
            == ("yes" if part["fit"] else "no"),
            f"{ref} 装配状态错误。",
        )
        ensure(
            match(instance["x"] * 0.0254, part["x"])
            and match(instance["y"] * 0.0254, part["y"])
            and instance["angle"] == part["angle"]
            and instance["layerId"] == part["layer"],
            f"{ref} 放置位置不符。",
        )
        fp = design(board, b["Footprint"], "FOOTPRINT")["PAD"]
        ensure(len(fp) == len(part["pads"]), f"{ref} 焊盘数量不符。")
        for pad in part["pads"]:
            if pad["npth"]:
                holes += 1
                continue
            num = str(pad["pad"])
            local = one((pid for pid, info in fp.items() if info["num"] == num), f"{ref}.{num}")
            key = json.dumps(["PAD_NET", bid, num, local], separators=(",", ":"))
            ensure(pcb["PAD_NET"][key]["padNet"] == pad["net"], f"{ref}.{num} 与网络不符。")
            pads += 1
            connected += bool(pad["net"])
    ensure(
        pads == len(pcb["PAD_NET"]) == pads_expected and connected == pads - nc_expected and holes == 2,
        "物理脚总数不符。",
    )
    ensure(
        len(pcb["POUR"]) == len(pcb["POURED"]) == 2
        and all(p["netName"] == "GND" for p in pcb["POUR"].values()),
        "缺少 GND 实铜。",
    )
    # 编辑器首次打开可能只调整索引 JSON 的缩进或键序。索引比字段，设计流比完整内容。
    # 单独比较图元数量无法发现移动点、删线后补线或改值。
    # 复算目录不写入待审计工程，客户端重新保存的工程也不冒充初始版本。
    with TemporaryDirectory(prefix="verify-c8-", dir=folder.parent) as tmp:
        serializer = write_project if profile == AUTO else export
        replica = serializer(Path(tmp), plan, copper)
        ensure(meta == json.loads(replica.read_text(encoding="utf-8")), "工程索引已改变。")
        files = ["sch/Main/MCU.esch2", "pcb/Layout.epcb2"]
        if has_board_link(plan):
            files.append("sch/Main/Main.ecfg")
        for file in files:
            if file == "sch/Main/MCU.esch2" and original:
                continue
            ensure(
                (directory / file).read_bytes() == (replica.parent / file).read_bytes(),
                f"{file} 已改变，请用编辑器复核当前版本。",
            )
    if return_geometry:
        # 只有全部流文件与复算件匹配后才共享几何，避免对另一份 plan.json 重复求解。
        return plan, copper
    return dict(
        ok=True,
        profile=plan["profile"],
        **({"revision": plan["revision"]} if "revision" in plan else {}),
        parts=len(parts),
        fitted=sum(p["fit"] for p in parts.values()),
        gpio=len(port_map(plan)),
        wire_net_labels="legacy" if original else "hidden",
        power_flags=flags.total(),
        ground_flags=flags["GND"],
        numbered_pads=pads,
        connected_pins=connected,
        nc=pads - connected,
        npth=holes,
        nets=len(plan["board"]["nets"]),
        segments=len(pcb["LINE"]),
        vias=len(pcb["VIA"]),
        filled_layers=len(pcb["POURED"]),
        **({"copper": measurements, "row_pitch_mm": plan["board"]["row_pitch_mm"]} if measurements else {}),
    )
