"""对模型和脚本开放的画板检查接口。入口为 python -m minboard rules。

规则定义、检查、失败时的动作码由生成器和独立复核共用。CLI 只输出 JSON，
不能通过传参修改正式板的验收线或导入任意脚本。
"""

import argparse
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

from .chips import C8, R8, Conflict, chip
from .layout import dimensions
from .pill.constraints import (
    GAP_MM, NOMINAL, STEP, SWD_NETS, USB_NETS, USB_PITCH_MM, USB_WIDTH_MM,
    VIA_PAD_MM, VSS_CAPS, limits, upper_io,
)

SCHEMA = "minboard.rules/v1"
# 每项给出适用输入、目标值、处理动作。probe 中的工艺尺寸由调用方单独提供。
RULES = {
    "GPIO_HEADERS": ("classic", {"pitch_mm": STEP, "missing": 0, "duplicates": 0}, "remap_by_signal"),
    "COPPER_GAP": ("geometry", {"min_mm": GAP_MM}, "separate_copper_edges"),
    "VIA_PAD": ("geometry", {"same_net_min_mm": VIA_PAD_MM}, "move_via_off_pad"),
    "EDGE_ANGLE": ("geometry", {"acute_notches": 0}, "repair_entry_then_reroute"),
    "GROUP_LAYER": ("geometry", {"layer": 1, "vias": 0}, "route_group_on_one_layer"),
    "USB_TRUNKS": ("classic", {"layer": 1, "width_mm": USB_WIDTH_MM, "min_axis_mm": USB_PITCH_MM},
                   "refanout_pair_from_pads"),
    "SOLID_RETURN": ("geometry", {"single_region": True, "full_width": True, "center_gap_mm": 0},
                     "clear_opposite_layer_and_repour"),
    "BRANCH_VIA": ("geometry", {"axis_offset_mm": 0, "outlet_offset_mm": 0}, "reuse_trunk_centerline"),
    "DECOUPLING_RETURN": ("classic", {"gap_mm": 0}, "protect_vss_to_cap_corridor"),
    "GROUND_CONTACT": ("classic", {"uncovered_smd": 0}, "reserve_ground_contact_and_repour"),
    "R02_RULES": ("native", {"configuration": "pill/r02_rules.json", "overrides": 0}, "stop_on_rule_change"),
    "NATIVE_DRC": ("native", {"schematic_issues": 0, "pcb_issues": 0, "ratlines": 0, "after_repour": True},
                   "repair_design_and_repeat_native"),
}


@lru_cache(maxsize=1)
def probe_schema():
    """局部输入的结构定义，同时供 list 输出和实际字段检查使用。几何语义由 probe 逐项核算。"""
    return json.loads(Path(__file__).with_name("probe.schema.json").read_bytes())


def catalog():
    """纯数据发现入口，不启动求解器或 EDA，便于调用方在第一次调用时决定流程。"""
    return {
        "ok": True, "schema": SCHEMA, "profile": "classic-auto", "units": "mm",
        "models": {name: limits(name) for name in NOMINAL},
        "layers": {"1": "top", "2": "bottom", "3": "both_mask"},
        "object_ids": {"T": "track_index_0", "V": "via_index_0", "P": "probe_pad_index_0"},
        "commands": {
            "plan": ["rules", "plan", "--chip", "R8", "--size", "80x35.56"],
            "probe": ["rules", "probe", "-"],
            "suggest_entry": ["rules", "probe", "examples/pad-entry.json", "--suggest-track", "0"],
            "saved_geometry": ["rules", "check", "<folder>"],
            "verify_native": ["rules", "check", "<folder>", "--native"],
        },
        "probe_example": "examples/rules-probe.json",
        "probe_schema": deepcopy(probe_schema()),
        "suggestion": {"input": "track_index_0", "rule": "EDGE_ANGLE", "format": "JSON Patch",
                       "candidate_status": "local_pass", "mutates_input": False, "requires_recheck": True,
                       "exit_code_describes": "original_input", "native_passed": False},
        "rules": [{"id": key, "scope": scope, "classic_target": spec, "action": action}
                  for key, (scope, spec, action) in RULES.items()],
        "exit_codes": {"0": "requested_checks_passed", "2": "rejected", "3": "io_error"},
        "acceptance": {"require": "native_passed", "allow_rule_changes": False, "probe_is_local_only": True},
    }


def routing_plan(model, text):
    """复用实际布局和预接代码，给出板框、端子、成组网络及要保留的回流带。"""
    from .pill.fanout import Fanout
    from .pill.flex import build, ports

    target = chip({"C8": C8.name, "R8": R8.name}.get(model.upper(), model.upper()))
    size = dimensions(text) if text else NOMINAL[target.name]
    design = build(target, size)
    board = design["board"]
    f = Fanout(design)
    return {
        "ok": True, "schema": SCHEMA, "stage": "plan", "native_passed": False, "target": target.name,
        "size_mm": size, "row_pitch_mm": board["row_pitch_mm"], "limits": limits(target.name),
        "top_group": upper_io(f.large) + SWD_NETS, "usb_trunks": list(USB_NETS),
        "track_fields": ["net", "layer", "width_mm", "points_mm"],
        "via_fields": ["net", "x_mm", "y_mm", "drill_mm", "outer_mm"],
        "preconnected_tracks": f.tracks, "preplaced_vias": f.vias,
        "vss_corridors_mm": f.returns, "vss_capacitors": VSS_CAPS[target.name],
        "pin_map": ports(design),
        "components": {part["ref"]: {"xy_mm": [part["x"], part["y"]], "layer": part["layer"],
                                     "angle_deg": part["angle"]} for part in board["parts"]},
        "generate": ["--profile", "classic-auto", "--chip", target.name,
                     "--size", f"{size[0]:g}x{size[1]:g}", "--out", "<new_folder>"],
    }


def report(stage, rows, **detail):
    """只能由全板复核和本次原生核查都通过的结果置 native_passed。"""
    failed = []
    statuses = {}
    for row in rows:
        rule = row["id"]
        if rule not in RULES or rule in statuses or row["status"] not in ("pass", "fail", "not_run"):
            raise Conflict("RULE_RESULT", "检查结果缺失、重复或版本不支持。", rule=rule)
        statuses[rule] = row["status"]
        if row["status"] == "fail":
            row["action"] = RULES[rule][2]
            failed.append(rule)
    if stage not in ("probe", "saved_geometry", "native") or not rows or (
            stage != "probe" and statuses.keys() != RULES.keys()):
        raise Conflict("RULE_RESULT", "未执行所有适用检查。")
    native = stage == "native" and all(s == "pass" for s in statuses.values())
    return {
        "schema": SCHEMA, "stage": stage, "ok": not failed and (stage != "native" or native),
        "native_passed": native, "failed": failed,
        "not_run": [k for k in RULES if statuses.get(k, "not_run") == "not_run"], "checks": rows, **detail,
    }


def board_report(plan, copper, pcb, native=None, *, checks=None):
    """成功的实铜核查允许直接复用，离线复查则从原始路径、焊盘与铺铜记录重新计算。"""
    from .pill.policy import classic, native_checks

    if checks is None:
        checks = classic(plan, copper)
    results = checks + native_checks(native, len(plan["board"]["nets"]))
    return report("native" if native is not None else "saved_geometry", results,
                  target=plan["target"], pcb_sha256=sha256(pcb.read_bytes()).hexdigest(),
                  size_mm=[plan["board"]["width_mm"], plan["board"]["height_mm"]])


def inspect(folder, *, native=False, exe="lceda-pro"):
    """先验证实际文件与可复算模型的一致性。手改稿不能继承旧版结果，不读取 verification.json。"""
    from .pill.check import inspect_template
    from .pill.design import AUTO, project_name
    from .readback import verify

    plan = json.loads((folder / "plan.json").read_bytes())
    if not isinstance(plan, dict) or plan.get("profile") != AUTO:
        raise Conflict("RULE_PROFILE", "整板复核支持 classic-auto 生成目录。")
    chip(plan["target"])
    name = project_name(plan)
    directory = folder / name
    pcb = directory / "pcb/Layout.epcb2"
    sources = (folder / "plan.json", directory / (name + ".eprj3"), pcb,
               directory / "sch/Main/MCU.esch2", directory / "sch/Main/Main.ecfg")

    def fingerprint():
        return tuple(sha256(path.read_bytes()).digest() for path in sources)

    before = fingerprint()
    plan, copper = inspect_template(folder, plan, return_geometry=True)
    readback = verify(folder, exe) if native else None
    result = board_report(plan, copper, pcb, readback)
    if before != fingerprint() or json.loads((folder / "plan.json").read_bytes()) != plan:
        raise Conflict("PROJECT_CHANGED", "核查期间文件已改变，请重新复核。")
    return result


class RuleParser(argparse.ArgumentParser):
    def error(self, message):
        raise Conflict("RULE_ARGUMENT", message)


def command(argv):
    p = RuleParser(prog="minboard rules", description="查询、试算或复核布线规则，默认不启动 EDA")
    actions = p.add_subparsers(dest="mode", required=True)
    actions.add_parser("list", help="规则 ID、限制、动作和调用入口")
    plan = actions.add_parser("plan", help="预览实际封装的布局、回流带及针序")
    plan.add_argument("--chip", required=True)
    plan.add_argument("--size")
    probe = actions.add_parser("probe", help="检查局部 JSON 几何，- 表示标准输入")
    probe.add_argument("input")
    probe.add_argument("--suggest-track", type=int, help="只试算指定走线的入盘修整，索引从 0 起，不写工程")
    verify = actions.add_parser("check", help="检查本工具生成的 Classic 目录")
    verify.add_argument("folder", type=Path)
    verify.add_argument("--native", action="store_true", help="另开离线副本重铺并查原生规则、网表与 DRC")
    verify.add_argument("--eda", help="本机 lceda-pro，仅配合 --native 使用")
    args = p.parse_args(argv)
    if args.mode == "list":
        return catalog()
    if args.mode == "plan":
        return routing_plan(args.chip, args.size)
    if args.mode == "probe":
        from .probe import probe_geometry, suggest_entry
        from shapely.errors import GEOSException

        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        try:
            data = json.loads(raw)
            if args.suggest_track is not None:
                rows, suggestion = suggest_entry(data, args.suggest_track)
                return report("probe", rows, suggestion=suggestion)
            return report("probe", probe_geometry(data))
        except GEOSException as exc:
            raise Conflict("PROBE_GEOMETRY", "局部铜形无效。") from exc
    if args.eda and not args.native:
        raise Conflict("RULE_ARGUMENT", "--eda 必须与 --native 一起使用。")
    return inspect(args.folder, native=args.native, exe=args.eda or "lceda-pro")


def main(argv):
    try:
        result = command(argv)
        status = 0 if result["ok"] else 2
    except Conflict as exc:
        result, status = {"ok": False, "error": exc.issue}, 2
    except ImportError:
        result, status = {"ok": False, "error": {"code": "ROUTER_GEOMETRY", "message": "请安装 requirements-classic.txt。"}}, 2
    except (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RecursionError):
        result, status = {"ok": False, "error": {"code": "RULE_INPUT", "message": "请核对 JSON 字段、几何和单位。"}}, 2
    except OSError as exc:
        result, status = {"ok": False, "error": {"code": "RULE_IO", "errno": exc.errno}}, 3
    if not result["ok"]:
        result.update(schema=SCHEMA, native_passed=False)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return status
