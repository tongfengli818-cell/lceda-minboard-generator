"""命令行入口。全程只读参考输入，完整生成后才公布新目录。"""

import argparse
from contextlib import contextmanager
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .audit import audit
from .chips import Conflict, chip
from .eda_cli import validate
from .eprj import export
from .importer import reference
from .layout import dimensions, layout
from .migrate import migrate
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
    write_csv(path / "nets.csv", ["网络", "全部端点"],
              ([net, " ".join(nodes)] for net, nodes in board["nets"].items()))


def parser():
    p = argparse.ArgumentParser(prog="minboard", description="多封装芯片最小系统板生成器")
    p.add_argument("--profile", choices=["core", "c8-mini", "c8-plus", "c8-classic"], default="core",
                   help="core 自定义迁移与预布局，c8-mini 精简双排针板，c8-plus 带扩展的双排针板，c8-classic 双跳帽 Type-C 经典板")
    p.add_argument("--chip", required=True, help="目标完整型号，例如 STM32F103C8T6")
    p.add_argument("--size", required=True, help="板框宽x高，以毫米计，例如 25x40")
    p.add_argument("--reference", type=Path, help="参考 JSON 或受支持的 .esch2 / .eprj3，省略时使用内置模板")
    p.add_argument("--eda", help="本机 lceda-pro 可执行文件路径，指定后强制进行严格格式检查")
    p.add_argument("--viewer-export", type=Path, help="可选，可信的 EasyEDA Viewer scripts/export.mjs 路径")
    p.add_argument("-o", "--out", type=Path, required=True, help="新输出目录，拒绝覆盖已有文件")
    return p


def generate_pill(args, target, size):
    """固定板也走新目录、静态检查和可选 CLI 检查，保留 core 入口的行为。"""
    from .pill.design import build, port_map
    from .pill.native import export as export_pill
    from .pill.template import require_profile, verified_copper
    from .pill.guide import guide

    require_profile(target, size, args.reference, args.profile)
    plan = build(args.profile)
    ports = port_map(plan)
    copper = verified_copper(plan)
    board = plan["board"]
    with new_folder(args.out) as path:
        write_json(path / "plan.json", plan)
        write_csv(path / "pin-map.csv", ["GPIO", "LQFP48脚号", "引出位置", "端子号", "使用条件"],
                  ([p["gpio"], p["mcu"], p["port"], p["number"], p["note"]] for p in ports))
        write_csv(path / "parts.csv", ["位号", "型号或数值", "封装", "默认装配", "用途", "层", "X_mm", "Y_mm", "角度_deg"],
                  ([p["ref"], p["value"], p["package"], "装配" if p["fit"] else "不装料", p["role"],
                    "顶" if p["layer"] == 1 else "底", p["x"], p["y"], p["angle"]] for p in board["parts"]))
        write_csv(path / "nets.csv", ["网络", "全部端点"],
                  ([name, " ".join(nodes)] for name, nodes in board["nets"].items()))
        index = export_pill(path, plan, copper)
        relative = index.relative_to(path).as_posix()
        static = audit(path)
        eda = validate(index, args.eda)
        images = export_images(index, args.viewer_export)
        write_json(path / "verification.json", {
            "input": plan["profile"], "static": static, "format": eda,
            "viewer_exported": bool(images), "native_checks": "not_run_by_generator",
        })
        guide(path, ports, relative, static, images)
    return {**static, "stage": "routed_template", "routed": True, "target": target.name,
            "size_mm": size, "output": str(args.out), "project": relative, "format_checked": eda["executed"]}


def run(args):
    target = chip(args.chip)
    size = dimensions(args.size)
    if getattr(args, "profile", "core") in ("c8-mini", "c8-plus", "c8-classic"):
        return generate_pill(args, target, size)
    data, origin = reference(args.reference, target)
    plan = migrate(data, target)
    board = layout(plan, size)
    plan.update(schema=3, board=board)
    with new_folder(args.out) as path:
        write_plan(path, data, plan)
        index = export(path, plan)
        relative = index.relative_to(path).as_posix()
        static = audit(path)
        eda = validate(index, args.eda)
        images = export_images(index, args.viewer_export)
        checks = {"input": origin, "static": static, "format": eda, "viewer_exported": bool(images),
                  "client_reopened": False, "native_netlist": False, "drc": False}
        write_json(path / "verification.json", checks)
        report(path, plan, checks, images)
    return {"ok": True, "stage": "placement", "routed": False,
            "source": plan["source"], "input": origin, "target": target.name, "size_mm": size,
            "parts": len(board["parts"]), "nets": len(board["nets"]),
            "connected_pins": sum(len(group) for group in board["nets"].values()),
            "output": str(args.out), "project": relative, "format_checked": eda["executed"]}


def main(argv=None):
    """正常结果与设计冲突均使用单行 JSON，供不同 Agent 或脚本一致处理。"""
    args = parser().parse_args(argv)
    try:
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
