"""命令行入口。全程只读参考输入，完整生成后才公布新目录。"""

import argparse
from contextlib import contextmanager
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import __version__
from .progress import listening, progress
from .audit import audit
from .chips import Conflict, chip
from .eda_cli import validate
from .eprj import export
from .importer import reference
from .layout import dimensions
from .configuration import inputs, prepare, review_rows
from .report import report
from .viewer import export_images


@contextmanager
def new_folder(dest: Path):
    """在同一文件系统暂存。拒绝复用现有目录，避免把上次成功误认为本次结果。"""
    def check():
        if dest.exists() or dest.is_symlink():
            raise Conflict("OUTPUT_EXISTS", "输出路径已经存在。请换一个新目录，原内容已保留。")

    check()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".minboard-", dir=dest.parent) as temp:
        stage = Path(temp) / "complete"
        stage.mkdir()
        yield stage
        check()
        stage.rename(dest)


def write_csv(file: Path, headings, rows):
    """带 BOM 的 UTF-8，方便 Windows 表格软件直接识别中文。"""
    with file.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headings)
        writer.writerows(rows)


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def write_plan(path: Path, reference: dict, plan: dict):
    """输出可独立复算的输入、逐脚变化、物料、针网和初步位置。"""
    board = plan["board"]
    write_json(path / "reference.json", reference)
    write_json(path / "plan.json", plan)
    write_csv(path / "pin-map.csv",
              ["管脚名", "源脚号", "目标脚号", "源网络", "目标网络", "变化"],
              ([r[k] for k in ("signal", "from", "to", "source_net", "target_net", "change")]
               for r in plan["changes"]))
    write_csv(path / "parts.csv",
              ["位号", "型号或数值", "封装", "用途", "关联管脚", "中心X_mm", "中心Y_mm", "角度_deg"],
              ([r[k] for k in ("ref", "value", "package", "role", "anchor", "x", "y", "angle")]
               for r in board["parts"]))
    write_csv(path / "peripheral-review.csv", ["位号", "源模板", "目标模板", "实际值", "处理", "原因", "待办"],
              review_rows(plan))
    write_csv(path / "nets.csv", ["网络", "全部端点"],
              ([net, " ".join(nodes)] for net, nodes in board["nets"].items()))


def parser():
    p = argparse.ArgumentParser(prog="minboard", description="多封装芯片最小系统板生成器",
                                epilog="子命令 doctor 检查环境，studio 打开工作台，rules --help 查看规则接口")
    p.add_argument("--version", action="version", version="MinBoard " + __version__)
    p.add_argument("--progress", action="store_true", help="将实际运行阶段写到标准错误，标准输出保留最终 JSON")
    p.add_argument("--profile", choices=["core", "c8-mini", "c8-plus", "c8-classic", "classic-auto"], default="core",
                   help="core 定制与迁移，配合 --route 布线，c8-mini 精简双排针板，c8-plus 带扩展的双排针板，c8-classic 固定经典板，classic-auto 可调尺寸 C8/R8 全 IO 双跳帽 Type-C 板")
    p.add_argument("--chip", required=True, help="目标完整型号，例如 STM32F103C8T6")
    p.add_argument("--size", required=True, help="板框宽x高，以毫米计，例如 25x40")
    p.add_argument("--reference", type=Path, help="参考 JSON 或受支持的 .esch2 / .eprj3，省略时使用内置模板")
    p.add_argument("--config", type=Path, help="核心板供电、SWD 及 GPIO 位置和针序的 JSON")
    p.add_argument("--target-pins", type=Path, help="核心板目标封装脚表 CSV，表头 chip,pad,signal")
    p.add_argument("--peripheral-rules", type=Path, help="核心板外围元件改值规则 JSON，需人工复核")
    p.add_argument("--route", action="store_true", help="core 自动布线并重铺验收。classic-auto 始终自动布线")
    p.add_argument("--inspect", action="store_true", help="core --route 同时重建制造层、核对钻后铜并生成双面联查页")
    p.add_argument("--adaptive", action="store_true", help="强制 core --route 用真实焊盘搜索，非默认配置自动启用")
    p.add_argument("--search", choices=("balanced", "thorough", "first"),
                   help="仅用于 classic-auto。balanced 平衡寻优（默认），thorough 扩大实测，first 保留首个合格解")
    p.add_argument("--eda", help="本机 lceda-pro 可执行文件路径，指定后强制进行严格格式检查")
    p.add_argument("--viewer-export", type=Path, help="可选，可信的 EasyEDA Viewer scripts/export.mjs 路径")
    p.add_argument("-o", "--out", type=Path, required=True, help="新输出目录，拒绝覆盖已有文件")
    return p


def generate_pill(args, target, size):
    """固定板保持原来入口。可调 Classic 必须完成布线、原生重铺、双端网表和重开验收。"""
    from .pill.design import AUTO, build, port_map
    from .pill.native import export as export_pill
    from .pill.template import require_profile, verified_copper
    from .pill.guide import guide

    auto = args.profile == AUTO
    if auto:
        from .pill.dynamic import route_board
        from .pill.flex import build as arrange
        from .pill.native import write_project
        from .readback import verify
        if args.reference is not None:
            raise Conflict("CLASSIC_REFERENCE", "可调 Classic 依据 R02 电路生成，不接受外部参考。")
        progress("design", "按真实针数检查封装、端子与板框")
        plan = arrange(target, size)
    else:
        require_profile(target, size, args.reference, args.profile)
        plan = build(args.profile)
    ports = port_map(plan)
    board = plan["board"]
    exe = (args.eda or "lceda-pro") if auto else args.eda
    with new_folder(args.out) as path:
        if auto:
            routing = {}
            copper, retries, geometry = route_board(plan, exe, search=getattr(args, "search", None) or "balanced",
                                                    report=routing)
            progress("project", "写入可编辑的原理图、封装与 PCB，逐脚复算")
            index = write_project(path, plan, copper)
        else:
            index = export_pill(path, plan, verified_copper(plan))
        write_json(path / "plan.json", plan)
        write_csv(path / "pin-map.csv", ["GPIO", target.package + "脚号", "引出位置", "端子号", "使用条件"],
                  ([p["gpio"], p["mcu"], p["port"], p["number"], p["note"]] for p in ports))
        write_csv(path / "parts.csv", ["位号", "型号或数值", "封装", "默认装配", "用途", "层", "X_mm", "Y_mm", "角度_deg"],
                  ([p["ref"], p["value"], p["package"], "装配" if p["fit"] else "不装料", p["role"],
                    "顶" if p["layer"] == 1 else "底", p["x"], p["y"], p["angle"]] for p in board["parts"]))
        write_csv(path / "nets.csv", ["网络", "全部端点"],
                  ([name, " ".join(nodes)] for name, nodes in board["nets"].items()))
        relative = index.relative_to(path).as_posix()
        static = audit(path)
        eda = validate(index, exe)
        checks = {"input": plan["profile"], "static": static, "format": eda}
        if auto:
            progress("native", "用专业版重开离线副本，复核双端网表与初开、重铺 DRC")
            artwork = bytearray()
            native = verify(path, exe, artwork=artwork)
            from .rules import board_report

            review = board_report(plan, copper, index.parent / "pcb/Layout.epcb2", native, checks=geometry)
            if not review["native_passed"]:
                raise Conflict("RULES_REJECTED", "画板检查未通过，不交付结果。", report=review)
            write_json(path / "design-check.json", review)
            routing["pcb_sha256"] = review["pcb_sha256"]
            write_json(path / "routing-review.json", routing)
            checks["routing_review"] = {"file": "routing-review.json", "selected": routing["selected"],
                                        "total": routing["quality"]["total"]}
            checks["design_check"] = {"file": "design-check.json", "passed": len(review["checks"]),
                                      "schema": review["schema"], "pcb_sha256": review["pcb_sha256"]}
            checks.update(client_reopened=True, native_netlist=True, drc=True, readback=native,
                          seed=plan["routing"]["seed"], previous_attempts=retries)
        else:
            checks["native_checks"] = "not_run_by_generator"
        images = export_images(index, args.viewer_export)
        if auto:
            from .pill.inspection import inspection

            progress("proof", "从原生铜层、钻带和探针表复算，核对正反面丝印与焊盘")
            proof = inspection(path, plan, copper, native, routing, artwork, images)
            write_json(path / "manufacturing-check.json", proof)
            checks["manufacturing"] = {"file": "manufacturing-check.json", "view": "inspection.html",
                                       "gerber_sha256": proof["gerber_sha256"],
                                       "connectivity": proof["connectivity"]}
        checks["viewer_exported"] = bool(images)
        write_json(path / "verification.json", checks)
        guide(path, ports, relative, static, images, plan=plan)
    return {**static, "stage": "routed_classic" if auto else "routed_template", "routed": True, "target": target.name,
            **({"native": native, "design_check": checks["design_check"],
               "routing_review": checks["routing_review"], "manufacturing": checks["manufacturing"]} if auto else {}),
            "size_mm": size, "output": str(args.out), "project": relative, "format_checked": eda["executed"]}


def run(args):
    target = chip(args.chip)
    size = dimensions(args.size)
    route = getattr(args, "route", False)
    inspect = getattr(args, "inspect", False)
    if inspect and not (route and getattr(args, "profile", "core") == "core"):
        raise Conflict("ROUTE_SCOPE", "--inspect 需与 core --route 一起使用。classic-auto 默认已启用制造层检查。")
    adaptive = getattr(args, "adaptive", False)
    if adaptive and not route:
        raise Conflict("ROUTE_SCOPE", "--adaptive 需与 core --route 一起使用。")
    if getattr(args, "profile", "core") != "core" and (adaptive or any(getattr(args, k, None) is not None
            for k in ("config", "target_pins", "peripheral_rules", "interface_data"))):
        raise Conflict("CONFIG_SCOPE", "接口、目标脚表、外围改值和 --adaptive 只用于 core。")
    if getattr(args, "profile", "core") == "classic-auto":
        return generate_pill(args, target, size)
    if getattr(args, "search", None):
        raise Conflict("ROUTE_SCOPE", "--search 只用于可调 Classic。")
    if route and getattr(args, "profile", "core") != "core":
        raise Conflict("ROUTE_SCOPE", "固定板型已包含布线，--route 可用于 core 和 classic-auto。")
    if getattr(args, "profile", "core") in ("c8-mini", "c8-plus", "c8-classic"):
        return generate_pill(args, target, size)
    progress("design", "核对源电路与目标封装的真实功能脚")
    data, origin = reference(args.reference, target)
    data, plan = prepare(data, target, size, inputs(args), generated=args.reference is None)
    board = plan["board"]
    exe = args.eda
    if route:
        from .routing import arrange, build_fill
        from .readback import verify
        progress("route", "按目标封装安排元件和走线")
        plan["sheet_revision"] = 2
        if adaptive or "config" in plan.get("inputs", {}):
            from .core_route import search
            search(plan)
        else:
            try:
                arrange(plan)
            except Conflict as exc:
                if exc.issue["code"] != "ROUTE_SCOPE":
                    raise
                from .core_route import search
                search(plan)
        exe = exe or "lceda-pro"
        inspect = inspect or "routing_grid" in plan
        if inspect:
            from .core_route import libraries
            libraries()
    with new_folder(args.out) as path:
        if route:
            progress("pour", "使用专业版离线副本重铺地铜")
            retries, comparison = [], None
            if "routing_grid" in plan:
                from .core_route import fill_checked, improve
                retries = fill_checked(plan, exe)
                comparison = improve(plan, exe)
            else:
                build_fill(plan, exe)
        progress("project", "生成文件夹工程，核对原理图、器件、焊盘和 PCB")
        write_plan(path, data, plan)
        index = export(path, plan)
        relative = index.relative_to(path).as_posix()
        static = audit(path)
        eda = validate(index, exe)
        images = export_images(index, args.viewer_export)
        for label, data_png in images.items():
            (path / ("schematic.png" if label == "原理图" else "pcb.png")).write_bytes(data_png)
        checks = {"input": origin, "static": static, "format": eda, "viewer_exported": bool(images),
                  "client_reopened": False, "native_netlist": False, "drc": False}
        if route:
            progress("native", "重开副本并核对双端网表、初开与重铺 DRC")
            # 首次打开也必须零飞线，不允许仅凭重铺后的状态交付。
            checks["previous_attempts"] = retries
            raw = bytearray() if inspect else None
            native = verify(path, exe, artwork=raw)
            checks.update(client_reopened=True, native_netlist=True, drc=True, readback=native)
            if inspect:
                progress("proof", "从制造层逐孔核对，复算钻后实铜与双面丝印")
                from .core_route import inspect_core
                routing, proof = inspect_core(path, index, plan, native, raw, images, comparison)
                write_json(path / "routing-review.json", routing)
                write_json(path / "manufacturing-check.json", proof)
                checks["routing_review"] = {"file": "routing-review.json", "selected": routing["selected"],
                                            "total": routing["quality"]["total"]}
                checks["manufacturing"] = {"file": "manufacturing-check.json", "view": "inspection.html",
                                           "gerber_sha256": proof["gerber_sha256"], "connectivity": proof["connectivity"]}
        write_json(path / "verification.json", checks)
        report(path, plan, checks, images)
    return {"ok": True, "stage": "routed_core" if route else "placement", "routed": route,
            "source": plan["source"], "input": origin, "target": target.name, "size_mm": size,
            "parts": len(board["parts"]), "nets": len(board["nets"]),
            "connected_pins": sum(len(group) for group in board["nets"].values()),
            "output": str(args.out), "project": relative, "format_checked": eda["executed"]}


def main(argv=None):
    """正常结果与设计冲突均使用单行 JSON，供不同 Agent 或脚本一致处理。"""
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "doctor":
        from .doctor import main as diagnose

        return diagnose(argv[1:])
    if argv and argv[0] == "rules":
        from .rules import main as check_rules

        return check_rules(argv[1:])
    if argv and argv[0] == "studio":
        from .studio import main as start

        return start(argv[1:])
    args = parser().parse_args(argv)
    try:
        def notify(stage, text):
            print(f"[{stage}] {text}", file=sys.stderr, flush=True)
        with listening(notify if args.progress else None):
            result, status = run(args), 0
    except Conflict as exc:
        result, status = {"ok": False, "error": exc.issue}, 2
    except OSError as exc:
        result = {"ok": False, "error": {"code": "OUTPUT_IO", "message": f"无法写入结果 ({exc.errno})。"}}
        status = 3
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return status


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
