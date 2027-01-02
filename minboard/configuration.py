"""核心板接口、目标脚表与外围改值规则。数据文件只表达有限的设计选项，不执行脚本。"""

import csv
import io
import json
from math import isfinite
import re

from .chips import Chip, Conflict, PROFILE, chip, required
from .layout import layout, passives
from .migrate import _unique_keys, migrate, validate

# 不改变外接稳压 3.3 V 约定。SWD4 省去排针上的复位，芯片 NRST 与滤波仍保留。
POWER = {"vcc-gnd": ["VCC3V3", "GND"], "gnd-vcc": ["GND", "VCC3V3"]}
SWD = {"swd5": ["VCC3V3", "SWDIO", "GND", "SWCLK", "NRST"],
       "swd4": ["VCC3V3", "SWDIO", "GND", "SWCLK"]}
EDGES = {"left", "right", "top", "bottom"}
LIMIT = 65536


def need(ok, message, code="CONFIG"):
    if not ok:
        raise Conflict(code, message)


def read_input(path):
    """先限制字节数，文件名及绝对路径不进入对外交付的工程。"""
    try:
        with path.open("rb") as src:
            data = src.read(LIMIT + 1)
        need(len(data) <= LIMIT, "单个设计选项文件不能超过 64 KiB。")
        return data.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise Conflict("CONFIG_READ", "请检查设计选项文件路径与 UTF-8 编码。") from exc


def json_input(path):
    try:
        data = json.loads(read_input(path), object_pairs_hook=_unique_keys)
    except Conflict:
        raise
    except (ValueError, RecursionError) as exc:
        raise Conflict("CONFIG_READ", "设计参数需为有效的 UTF-8 JSON 对象。") from exc
    need(isinstance(data, dict), "设计参数应为 JSON 对象。")
    return data


def read_pins(path):
    """CSV 允许换序。按实体焊盘号核实，不能让一行缺失导致后续全部错位。"""
    try:
        table = csv.reader(io.StringIO(read_input(path), newline=""), strict=True)
        need(next(table, None) == ["chip", "pad", "signal"], "表头应为 chip,pad,signal。", "PIN_TABLE")
        rows = []
        for pos, row in enumerate(table, 2):
            need(len(row) == 3 and re.fullmatch(r"[1-9][0-9]?", row[1]),
                 f"脚表第 {pos} 行需要型号、正整数脚号和管脚名。", "PIN_TABLE")
            rows.append([row[0], int(row[1]), row[2]])
        return rows
    except csv.Error as exc:
        raise Conflict("PIN_TABLE", "引脚表 CSV 引号或列数有误。") from exc


def checked_chip(target, rows):
    """目标针表须与已核对的 DS5319 封装逐脚相符。通过后以导入表重建迁移目标。"""
    count = len(target.pins)
    need(isinstance(rows, list) and len(rows) == count,
         f"{target.package} 应有 {count} 条目标脚记录。", "PIN_TABLE")
    signals = {}
    for row in rows:
        need(isinstance(row, list) and len(row) == 3, "脚表需要三列。", "PIN_TABLE")
        model, n, name = row
        need(model == target.name and type(n) is int and 1 <= n <= count,
             "脚表型号或焊盘号与目标封装不符。", "PIN_TABLE")
        need(n not in signals, f"目标引脚 U1.{n} 重复。", "PIN_TABLE")
        actual = target.pins[n-1]
        if actual != name:
            raise Conflict("PIN_TABLE", f"{model} U1.{n} 应为 {actual}，请核对所选封装和视角。", pad=n, expected=actual)
        signals[n] = name
    return Chip(target.name, tuple(signals[i+1] for i in range(count)), target.land_span_mm)


def header(data, target, fields, description):
    need(isinstance(data, dict) and not data.keys()-fields-{"schema", "target"}
         and type(data.get("schema")) is int and data["schema"] == 1 and data.get("target") == target.name,
         f"{description}需要 schema=1、对应的完整目标型号及受支持的字段。")


def interfaces(config, target):
    """偏移以排针中心为基准，沿板坐标正方向，横边向右、竖边向上，单位 mm。"""
    header(config, target, {"power", "swd", "gpio"}, "接口配置")
    for group, field, choices in (("power", "order", POWER), ("swd", "mode", SWD), ("gpio", "signals", None)):
        obj = config.get(group, {})
        need(isinstance(obj, dict) and not obj.keys()-{"edge", "offset_mm", field},
             f"{group} 的接口字段不正确。")
        edge, delta = obj.get("edge", "bottom"), obj.get("offset_mm", 0)
        need(type(edge) is str and edge in EDGES, f"{group} 需要 left、right、top 或 bottom 板边。")
        need(type(delta) in (int, float) and -200 <= delta <= 200 and isfinite(delta)
             and round(delta, 3) == delta, f"{group} 的中心偏移应为有限毫米数，最多三位小数。")
        if field in obj and choices:
            need(type(obj[field]) is str and obj[field] in choices,
                 f"{group}.{field} 支持 {'、'.join(choices)}。")
    gpio = config.get("gpio", {})
    if "signals" in gpio:
        pairs = gpio["signals"]
        need(isinstance(pairs, list) and len(pairs) <= len(target.pins), "GPIO 应为有序的引出清单。")
        seen = set()
        for pair in pairs:
            need(isinstance(pair, list) and len(pair) == 2 and all(type(t) is str for t in pair),
                 "GPIO 每项应包含功能脚名与网名。")
            pin = pair[0]
            need(pin in target.pads() and pin not in required(target) and pin not in seen,
                 f"{pin} 在目标封装上不存在、已用或重复指定。", "GPIO_PIN")
            seen.add(pin)
        need(pairs or set(gpio) == {"signals"}, "不引出 GPIO 时请移除 J3 位置选项。")
    return gpio.get("signals")


def reference_for(data, target, config, *, generated):
    """普通模式按用户顺序合成 J3，迁移模式保留参考设计，不允许用配置抹掉原信号。"""
    pairs = interfaces(config, target)
    if pairs is None:
        return data
    if not generated:
        source, nets = validate(data)
        expected = [[k, n] for k, n in nets.items() if k not in required(source)]
        need(expected == pairs, "GPIO 指定内容与原图不一致。迁移时保留原有信号和排针顺序。", "GPIO_REFERENCE")
        return data
    core, pads = required(target), target.pads()
    wired = [[n, p, core[p]] for p, n in pads.items() if p in core]
    wired.extend([pads[p], p, name] for p, name in pairs)
    used = {n for n, _, _ in wired}
    return {"profile": PROFILE, "chip": target.name, "connections": wired,
            "unused": [n for n in pads.values() if n not in used]}


def changes(target, rules):
    """只处理模板中现有的非极性阻容，核对原值、量纲与改值原因。电气适用性留给工程师复核。"""
    header(rules, target, {"changes"}, "外围规则")
    items = rules.get("changes")
    need(isinstance(items, list) and items, "外围规则至少包含一项 changes。", "PERIPHERAL_RULE")
    current = {ref: value for ref, value, *_ in passives(target)}
    updated = {}
    for item in items:
        need(isinstance(item, dict) and set(item) == {"ref", "expected", "value", "reason"} and
             all(type(t) is str for t in item.values()), "每条规则需要 ref、expected、value、reason。", "PERIPHERAL_RULE")
        ref, reason = item["ref"], item["reason"]
        need(ref in current and ref not in updated and current[ref] == item["expected"],
             f"{ref} 不在目标外围中、重复或原值不符，请核对 BOM。", "PERIPHERAL_RULE")
        value = item["value"]
        suffix = r"(?:pF|nF|uF)" if ref[0] == "C" else r"(?:R|k|M)"
        need(re.fullmatch(r"(?:[1-9][0-9]{0,2}(?:\.[0-9]{1,2})?|0\.(?:[1-9]|[0-9][1-9]))"+suffix, value)
             and value != current[ref], f"{ref} 需要新的正数及明确单位。", "PERIPHERAL_RULE")
        need(1 <= len(reason) <= 160 and reason.isprintable() and reason == reason.strip()
             and reason[0] not in "=+-@", "请填写简短的改值原因，不得含控制符或公式。", "PERIPHERAL_RULE")
        updated[ref] = value
    return updated


def inputs(args):
    """外部 JSON、CSV 与浏览器表单最终都使用相同的可重放参数。"""
    spec = {}
    for key, reader in (("config", json_input), ("target_pins", read_pins), ("peripheral_rules", json_input)):
        path = getattr(args, key, None)
        if path is not None:
            spec[key] = reader(path)
    if hasattr(args, "interface_data"):
        need("config" not in spec, "接口参数来源重复。")
        spec["config"] = args.interface_data
    return spec


def prepare(data, target, size, spec, *, generated=False):
    """原始参考、引脚表与声明式规则生成统一计划。复核再走一遍，检查所有实际物料与焊盘。"""
    need(isinstance(spec, dict) and not spec.keys()-{"config", "target_pins", "peripheral_rules"},
         "不支持的配置字段。")
    if "target_pins" in spec:
        target = checked_chip(target, spec["target_pins"])
    config = spec.get("config", {"schema": 1, "target": target.name})
    data = reference_for(data, target, config, generated=generated)
    plan = migrate(data, target)
    if spec:
        plan["inputs"] = spec
    values = changes(target, spec["peripheral_rules"]) if "peripheral_rules" in spec else {}
    plan.update(schema=3, board=layout(plan, size, config=config, values=values))
    return data, plan


def review_rows(plan):
    """保留自动增减与工程师改值两类来源，避免把模板差异当成用户批准。"""
    source = {r: v for r, v, *_ in passives(chip(plan["source"]))}
    target = {r: v for r, v, *_ in passives(chip(plan["target"]))}
    actual = {p["ref"]: p["value"] for p in plan["board"]["parts"]}
    edits = {x["ref"]: x for x in plan.get("inputs", {}).get("peripheral_rules", {}).get("changes", [])}
    for ref in sorted(set(source) | set(target)):
        state = "新增" if ref not in source else "移除" if ref not in target else "沿用"
        reason = "电源脚数量变化" if state != "沿用" else ""
        if ref in edits:
            state = "新增并改值" if state == "新增" else "改值"
            reason = edits[ref]["reason"]
        yield [ref, source.get(ref, ""), target.get(ref, ""), actual.get(ref, ""), state,
               reason, "请人工复核" if state != "沿用" else ""]
