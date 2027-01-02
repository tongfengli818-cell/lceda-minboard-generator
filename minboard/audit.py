"""只读复核本生成器的文件夹工程，不用于解析任意外部 EDA 工程。

检查器独立从落盘图元取数，不调用导出器的元件 ID、引脚坐标或单位转换函数。
其结论仅代表所实现的静态几何和引用检查，不能代替编辑器自己的网表。
"""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

from .chips import Conflict, chip
from .layout import dimensions
from .configuration import prepare
from .migrate import read_reference


def ensure(condition, message):
    if not condition:
        raise Conflict("PROJECT_MISMATCH", message)


def one(values, what):
    values = list(values)
    ensure(len(values) == 1, f"{what} 应恰有一条记录，实际 {len(values)}。")
    return values[0]


def stream(path):
    """分离文档与图元，拒绝缺终止符和重名 ID，避免覆盖早先记录。"""
    docs = {}
    current = None
    seen = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        header, split, content = line.partition("||")
        ensure(split and content.endswith("|"), f"{path.name} 存在不完整记录。")
        h, data = json.loads(header), json.loads(content[:-1])
        kind = h["type"]
        if kind == "DOCHEAD":
            uuid = data["uuid"]
            ensure(uuid not in docs, "重复的库或设计文档。")
            current = defaultdict(dict)
            docs[uuid] = data["docType"], current
            seen = set()
        else:
            key = h["id"]
            ensure(current is not None and key not in seen, f"{path.name} 的图元缺文档或 ID 重复。")
            current[kind][key] = data
            seen.add(key)
    return docs


def check_schematic_config(path, owner, board):
    """从工程的原理图实体独立核对归属。ecfg 末条没有图元流的终止竖线。"""
    ensure(path.is_file(), "缺少原理图归属配置 Main.ecfg。")
    rows = path.read_text(encoding="utf-8").splitlines()
    ensure(len(rows) == 2 and rows[0].endswith("|"), "原理图归属配置格式不符。")
    head, raw = rows[0][:-1].split("||", 1)
    key, body = rows[1].split("||", 1)
    doc, meta = json.loads(raw), json.loads(body)
    ensure(json.loads(head)["type"] == "DOCHEAD" and doc["docType"] == "SCH"
           and doc["uuid"] == owner and json.loads(key)["type"] == "META"
           and meta["title"] == "Main" and meta["board"] == board, "原理图与 PCB 归属不同。")


def attrs(doc):
    table = defaultdict(dict)
    for row in doc["ATTR"].values():
        owner, key = row["parentId"], row["key"]
        ensure(key not in table[owner], f"对象 {owner} 的 {key} 重复。")
        table[owner][key] = row["value"]
    return table


def match(value, target):
    """PCB 序列化保留 6 位 mil，到 mm 后按 0.00001 mm 比较，容差不用于设计规则。"""
    return math.isclose(value, target, rel_tol=0, abs_tol=1e-5)


def design(docs, key, kind):
    doc_type, doc = docs[key]
    ensure(doc_type == kind, f"索引指向的对象并非 {kind}。")
    return doc


def components(doc, library, expected, schematic):
    """检查器件到嵌入符号、封装的引用，并确认原理图与 PCB 的跨页身份。"""
    properties = attrs(doc)
    result = {}
    for cid, instance in doc["COMPONENT"].items():
        fields = properties[cid]
        ref = fields["Designator"]
        ensure(ref in expected and ref not in result, f"未知或重复位号 {ref}。")
        part = expected[ref]
        device = design(library, fields["Device"], "DEVICE")["META"]["META"]["attributes"]
        fp = design(library, fields["Footprint"], "FOOTPRINT")
        sym = design(library, device["Symbol"], "SYMBOL")
        ensure(device["Footprint"] == fields["Footprint"] and device["Value"] == part["value"]
               and fp["META"]["META"]["title"] == part["package"]
               and sym["META"]["META"]["title"] == part["package"],
               f"{ref} 的规格或封装未绑定到预期器件。")
        ensure(device["Convert to PCB"] == "yes" and device["Add into BOM"] == "yes",
               f"{ref} 未进入 PCB 或 BOM。")
        if schematic:
            ensure(fields["Symbol"] == device["Symbol"] and fields["Value"] == part["value"]
                   and instance["partId"] in sym["PART"] and instance["rotation"] == 0
                   and not instance["isMirror"], f"{ref} 的符号或引用方向不符。")
            linked = fields["Unique ID"]
        else:
            linked = instance["attrs"]["Unique ID"]
        result[ref] = (cid, instance, (linked, fields["Device"], fields["Footprint"]), sym, fp)
    ensure(set(result) == set(expected), "器件清单有缺失。")
    ensure(len({p[2][0] for p in result.values()}) == len(result), "多个位号共用了同一关联 ID。")
    return result


def wires(doc):
    """以 WIRE 分组检查正交分段。每条母线的所有端点必须互相可达。"""
    names = attrs(doc)
    segments, points = defaultdict(list), defaultdict(set)
    for row in doc["LINE"].values():
        wid = row["lineGroup"]
        a, b = (row["startX"], row["startY"]), (row["endX"], row["endY"])
        ensure(a != b and (a[0] == b[0] or a[1] == b[1]), "导线含零长度或非正交段。")
        segments[wid].append((a, b))
        points[wid].update((a, b))
    ensure(set(segments) == set(doc["WIRE"]), "原理图有空网络或孤立线段。")
    node = {}
    for wid, edges in segments.items():
        net = names[wid]["NET"]
        reached = {edges[0][0]}
        # 从任一线段出发，直到没有新增可达端点。
        while True:
            count = len(reached)
            for a, b in edges:
                if a in reached or b in reached:
                    reached.update((a, b))
            if len(reached) == count:
                break
        ensure(reached == points[wid], f"{net} 同组导线分离。")
        for point in reached:
            ensure(point not in node, f"{net} 在 {point} 与其他线组相交。")
            node[point] = (wid, net)
    return node, segments


def touches(point, edge):
    """仅用于已确认正交的线段。"""
    return all(min(a, b) <= coord <= max(a, b) for coord, a, b in zip(point, *edge))


def check_sheet(sheet, items, labels, *, require_nc=False):
    """用实际 PIN 外端点识别针网。线条中部意外穿过其他引脚也应阻断。"""
    nodes, lines = wires(sheet)
    claims, used, pins = {}, set(), {}
    open_pins = {}
    for ref, (cid, inst, _, sym, _) in items.items():
        names = attrs(sym)
        for key, pin in sym["PIN"].items():
            number = int(names[key]["Pin Number"])
            tag = f"{ref}.{number}"
            ensure(tag not in pins and pin["partId"] == inst["partId"], f"{tag} 重号或单元错配。")
            if ref == "U1":
                ensure(names[key]["Pin Name"] == labels[number], f"{tag} 的功能名不符。")
            if ref[0] in "CR":
                ensure((pin["y"], pin["rotation"]) == {1: (20, 270), 2: (-20, 90)}[number],
                       f"{tag} 竖向针脚没有朝向符号本体。")
            pos = (inst["x"] + pin["x"], inst["y"] + pin["y"])
            ensure(pos not in claims, f"{tag} 与其他引脚位置重合。")
            claims[pos] = tag
            wid, net = nodes.get(pos, (None, None))
            if wid:
                used.add(wid)
            else:
                open_pins[f"{cid}-{key}"] = pos
            pins[tag] = net
    ensure(set(lines) == used, "存在没有接到任何引脚的导线。")
    for wid, group in lines.items():
        for edge in group:
            for pos, tag in claims.items():
                ensure(not touches(pos, edge) or pos in edge, f"导线从 {tag} 中部穿过。")
            for other, (oid, _) in nodes.items():
                ensure(wid == oid or not touches(other, edge), "两组导线发生意外搭接。")
    # 老模板没有 NC 属性；新模板要求每个未接 PIN 恰有一个原生 NC，已接脚不得出现 NC。
    marks = [p for p in sheet["ATTR"].values() if p["key"] == "NO_CONNECT"]
    if require_nc or marks:
        observed = {p["parentId"]: (p["x"], p["y"]) for p in marks}
        ensure(len(marks) == len(observed) and observed == open_pins
               and all(p["value"] == "yes" and not p["valueVisible"] for p in marks),
               "原理图无连接标记与实际未接引脚不一致。")
    return pins


def check_pcb(doc, items, expected, board):
    """由焊盘局部坐标和元件角度独立恢复绝对位置。覆盖悬空脚和通孔。"""
    outline = one((p for p in doc["POLY"].values() if p["polyType"] == "BOARD_OUTLINE"), "板框")
    shape, x, y, width, height, a, b = outline["path"]
    ensure(shape == "R" and x == a == b == 0 and y == height and outline["layerId"] == 11
           and match(width * 0.0254, board["width_mm"]) and match(height * 0.0254, board["height_mm"]),
           "板框尺寸、原点或所在层错误。")
    if board["routed"]:
        ensure(doc["LINE"] and doc["VIA"] and len(doc["POUR"]) == len(doc["POURED"]) == 2,
               "布线或双面实铜缺失。")
    else:
        ensure(not any(doc[k] for k in ("LINE", "VIA", "POUR", "POURED")), "预布局出现意外铜图元。")
    layers = {v["layerId"] for v in doc["LAYER"].values() if v["use"] and
              v["layerType"] in ("TOP", "BOTTOM", "SIGNAL")}
    ensure(layers == {1, 2}, "铜层定义与双层预布局不符。")
    nets = {json.loads(k)[1] for k in doc["NET"]} - {""}
    ensure(nets == set(board["nets"]), "PCB 网络表有缺失或多余名称。")
    links = {}
    for key, record in doc["PAD_NET"].items():
        kind, cid, num, pid = json.loads(key)
        ensure(kind == "PAD_NET" and (cid, num, pid) not in links, "焊盘网名键重复或格式错误。")
        links[cid, num, pid] = record["padNet"] or None
    pins = {}
    for ref, (cid, inst, _, _, fp) in items.items():
        part = expected[ref]
        ensure(inst["layerId"] == 1 and inst["angle"] == part["angle"]
               and all(match(inst[k] * 0.0254, part[k]) for k in ("x", "y")), f"{ref} 放置不符。")
        theta = math.radians(inst["angle"])
        c, s = math.cos(theta), math.sin(theta)
        for pid, pad in fp["PAD"].items():
            num = pad["num"]
            tag = f"{ref}.{num}"
            key = (cid, num, pid)
            ensure(key in links and tag not in pins, f"{tag} 的物理焊盘没有唯一对应的 PAD_NET。")
            pins[tag] = links.pop(key)
            target = part["pads"][int(num) - 1]
            x, y = pad["centerX"], pad["centerY"]
            pos = ((inst["x"] + x * c - y * s) * 0.0254, (inst["y"] + x * s + y * c) * 0.0254)
            land = pad["defaultPad"]
            w, h = land["width"] * 0.0254, land["height"] * 0.0254
            if inst["angle"] % 180:
                w, h = h, w
            drill = pad["hole"]
            ensure(match(pos[0], target["x"]) and match(pos[1], target["y"]) and
                   match(w, target["w"]) and match(h, target["h"]) and pad["padAngle"] == 0
                   and pad["layerId"] == (12 if target["drill"] else 1)
                   and match(drill["width"] * 0.0254 if drill else 0, target["drill"]),
                   f"{tag} 焊盘位置、朝向、孔径或尺寸有误。")
    ensure(not links, "存在没有对应焊盘的网络引用。")
    return pins


def inspect(index, plan):
    """对照落盘工程索引、符号/封装引用、几何连接和目标清单。"""
    meta = json.loads(index.read_text(encoding="utf-8"))
    ensure(meta["name"] == index.stem == index.parent.name and meta["format"] == "folder",
           "工程目录和索引名称不一致。")
    profile = meta["profile"]
    board_key = one(profile["boards"], "板子")
    sch_key = one(profile["schematics"], "原理图")
    page_key = one(profile["sheets"], "图页")
    pcb_key = one(profile["pcbs"], "PCB")
    for label, key in (("boards", board_key), ("schematics", sch_key), ("sheets", page_key), ("pcbs", pcb_key)):
        ensure(profile[label][key]["uuid"] == key, "索引内部 ID 不一致。")
    ensure(profile["schematics"][sch_key]["board"] == profile["pcbs"][pcb_key]["board"] == board_key
           and profile["sheets"][page_key]["schematic_uuid"] == sch_key
           and profile["schematics"][sch_key]["name"] == "Main"
           and profile["sheets"][page_key]["title"] == "MCU"
           and profile["pcbs"][pcb_key]["title"] == "Layout", "索引跨文档关联错误。")
    sch_files = stream(index.parent / "sch/Main/MCU.esch2")
    pcb_files = stream(index.parent / "pcb/Layout.epcb2")
    sheet = design(sch_files, page_key, "SCH_PAGE")
    pcb = design(pcb_files, pcb_key, "PCB")
    ensure(sheet["META"]["META"]["schematic"] == sch_key and pcb["META"]["META"]["board"] == board_key,
           "图页或 PCB 缺少对应的上级文档。")
    ensure({k: v for k, v in sch_files.items() if k != page_key}
           == {k: v for k, v in pcb_files.items() if k != pcb_key}, "两份内嵌器件库不一致。")
    board = plan["board"]
    parts = {obj["ref"]: obj for obj in board["parts"]}
    sch_items = components(sheet, sch_files, parts, True)
    pcb_items = components(pcb, pcb_files, parts, False)
    owner_file = index.parent / "sch/Main/Main.ecfg"
    if plan["schema"] == 3:
        check_schematic_config(owner_file, sch_key, board_key)
        # 回读实际实例顺序。只比较原理图和 PCB 的 Unique ID 会遗漏通道号失配。
        for seq, ref in enumerate(sch_items, 1):
            instance = pcb_items[ref][1]
            ensure(instance["attrs"].get("Channel ID") == f"$1I{seq}", f"{ref} 的器件通道号不符。")
    else:
        # 只兼容原始的旧输出。新工程缺配置时，不允许把版本号调低绕过关联检查。
        ensure(not owner_file.exists() and all("Channel ID" not in t[1]["attrs"] for t in pcb_items.values()),
               "旧版格式与实际工程关联字段不一致。")
    for ref in parts:
        ensure(sch_items[ref][2] == pcb_items[ref][2], f"{ref} 跨文档器件身份不符。")
    labels = {p["pad"]: p["signal"] for p in plan["pins"]}
    actual_sch = check_sheet(sheet, sch_items, labels, require_nc=plan["schema"] == 3)
    actual_pcb = check_pcb(pcb, pcb_items, parts, board)
    for ref, part in parts.items():
        for p in part["pads"]:
            tag = f"{ref}.{p['pad']}"
            ensure(tag in actual_sch and tag in actual_pcb
                   and actual_sch[tag] == actual_pcb[tag] == p["net"],
                   f"{tag} 预期 {p['net']}，图页 {actual_sch.get(tag)}，PCB {actual_pcb.get(tag)}。")
    total = sum(len(p["pads"]) for p in parts.values())
    ensure(len(actual_sch) == len(actual_pcb) == total, "针脚、焊盘总数不符。")
    connected = sum(bool(net) for net in actual_sch.values())
    hidden = sorted(row["value"] for row in pcb["ATTR"].values()
                    if row["key"] == "Designator" and not row["valueVisible"])
    return {"ok": True, "parts": len(parts), "physical_pads": total, "net_assigned": connected,
            "open": total - connected, "nets": len(board["nets"]), "index_links": True,
            "hidden_designators": hidden}


def audit(folder: Path):
    """从保存的参考和目标重新编译，防止拿已损坏的 plan.json 当成正确答案。"""
    try:
        stored = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
        if stored.get("profile") in ("c8-plus", "c8-mini", "c8-classic", "classic-auto"):
            from .pill.check import inspect_template
            return inspect_template(folder, stored)
        target = chip(stored["target"])
        board = stored["board"]
        size = dimensions(f"{board['width_mm']}x{board['height_mm']}")
        _, plan = prepare(read_reference(folder / "reference.json"), target, size, stored.get("inputs", {}))
        schema = stored["schema"]
        ensure(type(schema) is int and schema in (1, 3), "不支持的预布局工程格式。")
        plan["schema"] = schema
        if board.get("routed"):
            from .routing import arrange, check_fill
            from .eprj import identity
            from .pcb import make_pcb
            ensure(schema == 3, "自动布线要求当前工程格式。")
            if "sheet_revision" in stored:
                ensure(stored["sheet_revision"] == 2, "未知原理图标注版本。")
                plan["sheet_revision"] = 2
            check_fill(stored["filled"])
            plan["filled"] = stored["filled"]
            if "routing_grid" in stored:
                from .core_route import apply
                apply(plan, stored["routing_grid"])
            else:
                ensure("config" not in plan.get("inputs", {}), "自定义接口需要重新搜索走线。")
                arrange(plan)
            # 标准模板按针网求路径，动态版重放格点并核铜。填充另由客户端独立重铺。
            from .schematic import make_sheet
            channels = make_sheet(plan, identity(plan)).channels
            doc = make_pcb(plan, identity(plan), channels=channels)
            pcb_file = folder / ("MinBoard-" + target.name) / "pcb/Layout.epcb2"
            ensure(pcb_file.read_bytes().endswith("".join(doc.lines).encode()), "布线或铺铜与复算不符。")
        ensure(plan == stored, "保存的计划与参考输入复算不符。")
        name = "MinBoard-" + target.name
        return inspect(folder / name / (name + ".eprj3"), plan)
    except Conflict:
        raise
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError) as exc:
        raise Conflict("PROJECT_READ", "输出文件有缺失或格式错误，无法完成静态核对。") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读核对本工具生成的结果目录")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(audit(args.folder), ensure_ascii=False))
    except Conflict as exc:
        print(json.dumps({"ok": False, "error": exc.issue}, ensure_ascii=False))
        raise SystemExit(2)
