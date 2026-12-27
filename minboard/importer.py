"""只读导入受支持的单页嘉立创 EDA 参考电路，不依赖上一次生成的 JSON。

输入必须能逐件证明属于当前模板。遇到额外器件、陌生连接、悬空输入或
不同外围数值直接拒绝，防止把用户原有电路悄悄替换为内置默认值。
"""

from pathlib import Path

from .audit import attrs, check_schematic_config, check_sheet, components, design, ensure, one, stream
from .chips import PROFILE, Conflict, chip, required
from .layout import passives
from .migrate import example, read_reference, validate


def expected_parts(part, signals):
    """按本版电气模板构建对照清单，和参考图的几何布局无关。"""
    core = required(part)
    expected = {"U1": {"value": part.name, "package": part.package}}
    external = {"J1": ["VCC3V3", "GND"], "J2": ["VCC3V3", "SWDIO", "GND", "SWCLK", "NRST"]}
    if signals:
        external["J3"] = [*signals, "GND"]
    for ref, nets in external.items():
        count = len(nets)
        expected[ref] = {"value": f"1x{count}", "package": f"HDR1x{count}-P2.54", "nets": nets}
    for ref, value, anchor, _ in passives(part):
        expected[ref] = {"value": value, "package": ref[0] + "0603", "nets": [core[anchor], "GND"]}
    return expected


def page_from_index(index):
    """只识别固定的单页目录结构，不将外部文件字段拼接成待读取的路径。"""
    info = read_reference(index)
    profile = info["profile"]
    key = one(profile["sheets"], "参考图页")
    parent = one(profile["schematics"], "参考原理图")
    ensure(info["format"] == "folder" and profile["sheets"][key]["title"] == "MCU"
           and profile["schematics"][parent]["name"] == "Main"
           and profile["sheets"][key]["schematic_uuid"] == parent,
           "当前仅支持 Main / MCU 单页原理图，请先核对模板。")
    page = index.parent / "sch/Main/MCU.esch2"
    ensure(page.resolve().is_relative_to(index.parent.resolve()), "参考图页超出工程目录。")
    owner_file = page.with_name("Main.ecfg")
    # 兼容只有索引和图页的早期输入。一旦提供了实体配置，就必须与索引一致。
    if owner_file.exists() or owner_file.is_symlink():
        ensure(owner_file.resolve().is_relative_to(index.parent.resolve()), "原理图配置超出工程目录。")
        board = one(profile["boards"], "参考板")
        ensure(profile["schematics"][parent]["board"] == board, "参考原理图的板标识不符。")
        check_schematic_config(owner_file, parent, board)
    return page, key, parent


def extract(path: Path):
    """由图页和内嵌符号恢复 U1 各物理脚，按原 J3 针号重建用户引出顺序。"""
    page, key, parent = page_from_index(path) if path.suffix.lower() == ".eprj3" else (path, None, None)
    library = stream(page)
    sid = one((uid for uid, (kind, _) in library.items() if kind == "SCH_PAGE"), "参考图页")
    sheet = design(library, sid, "SCH_PAGE")
    ensure(all(kind in {"SYMBOL", "FOOTPRINT", "DEVICE", "SCH_PAGE"} for kind, _ in library.values()),
           "参考文件中含未支持的文档类型。")
    ensure(not key or (key == sid and sheet["META"]["META"]["schematic"] == parent),
           "参考工程索引与实际图页不一致。")
    extra = set(sheet) - {"META", "CANVAS", "RECT", "TEXT", "WIRE", "LINE", "COMPONENT", "ATTR"}
    ensure(not extra, "图页含未支持的图元，不能忽略。")
    fields = attrs(sheet)
    refs = {}
    for cid, obj in sheet["COMPONENT"].items():
        name = fields[cid]["Designator"]
        ensure(name not in refs, f"参考设计重复位号 {name}。")
        refs[name] = (cid, obj)
    ensure("U1" in refs, "找不到模板主控 U1。")
    source = chip(fields[refs["U1"][0]]["Value"])
    # 先按原图的 J3 针数恢复每个焊接端，再核对实际物料、封装和网名。
    io_count = 0
    if "J3" in refs:
        sym = design(library, fields[refs["J3"][0]]["Symbol"], "SYMBOL")
        io_count = len(sym["PIN"]) - 1
        ensure(1 <= io_count < len(source.pins), "J3 针数超出模板范围。")
    items = components(sheet, library, expected_parts(source, [None] * io_count), True)
    actual = check_sheet(sheet, items, dict(enumerate(source.pins, 1)))
    io = [actual[f"J3.{i}"] for i in range(1, io_count + 1)]
    ensure(None not in io and len(set(io)) == len(io), "J3 引出脚悬空或重名。")
    spec = expected_parts(source, io)
    off_chip = {f"{ref}.{i}": net for ref, p in spec.items() if ref != "U1"
                for i, net in enumerate(p["nets"], 1)}
    ensure({k: v for k, v in actual.items() if not k.startswith("U1.")} == off_chip,
           "参考图的外围连接与当前模板不同，请保留原件并核对。")
    ensure({k for k in actual if k.startswith("U1.")} == {f"U1.{p}" for p in source.pads().values()},
           "主控针数不完整。")

    core = required(source)
    used, unused, signals = [], [], {}
    for label, n in source.pads().items():
        net = actual[f"U1.{n}"]
        if net is None:
            unused.append(n)
        elif label in core:
            used.append([n, label, net])
        else:
            ensure(net not in signals, f"同一引出网络 {net} 连接多个 IO。")
            signals[net] = [n, label, net]
    ensure(set(signals) == set(io), "J3 与主控的用户引出网络无法一一对应。")
    data = {"profile": PROFILE, "chip": source.name, "connections": used + [signals[k] for k in io],
            "unused": unused}
    validate(data)
    return data


def reference(path: Path | None, target):
    """仅在明确未提供外部参考时使用模板，文件解析失败绝不回退。"""
    if path is None:
        return example(target), "template"
    suffix = path.suffix.lower()
    if suffix == ".json":
        return read_reference(path), "json"
    if suffix not in {".esch2", ".eprj3"}:
        raise Conflict("REFERENCE_TYPE", "只支持模板 JSON、单页 .esch2 或固定结构的 .eprj3 索引。")
    try:
        return extract(path), suffix[1:]
    except Conflict:
        raise
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError) as exc:
        raise Conflict("REFERENCE_READ", "无法确认参考图页，需提供受支持的单页原理图及内嵌器件。") from exc
