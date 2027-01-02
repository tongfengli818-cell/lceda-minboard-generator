"""可调 Classic 的生成和验收。仅在离线副本求铜，不读用户当前窗口，不改原生设计规则。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from ..chips import C8, Conflict
from ..eprj import identity
from ..routing import read_fill
from ..progress import progress
from .autoroute import Fanout, paths, solve
from .native import write_project


def geometry_tools():
    """可调 Classic 才需要 GEOS，保留旧的固定板和迁移流程的标准库入口。"""
    try:
        import shapely

        if int(shapely.__version__.split(".")[0]) < 2:
            raise ImportError
        from .geometry import validate
        from .plane import planes, usb_return
        from .stitch import stitch
    except ImportError as exc:
        raise Conflict(
            "ROUTER_GEOMETRY", "可调 Classic 需要 Shapely 2，请先安装 requirements-classic.txt。"
        ) from exc
    return validate, planes, usb_return, stitch


def check_channels(plan, response):
    """区分导入网表差异和寻路失败。改走线无法纠正器件实例或针网不一致。"""
    expected = {part["ref"] for part in plan["board"]["parts"]}
    schematic = {p["ref"]: p["channel"] for p in response["sch"]}
    pcb = {p["ref"]: p["channel"] for p in response["pcb"]}
    changes = sorted(
        ref
        for ref in expected | schematic.keys() | pcb.keys()
        if ref not in expected or not schematic.get(ref) or schematic[ref] != pcb.get(ref)
    )
    if changes or "Netlist Error" in response["after"]["violations"]:
        raise Conflict(
            "CLASSIC_NETLIST",
            "原理图与 PCB 存在网表或通道差异，请核对导入变更。",
            channels=[(ref, schematic.get(ref), pcb.get(ref)) for ref in changes],
        )


def pour(plan, cu, exe):
    """首次生成的临时板只有 POUR。由客户端重铺和检查，成功后只取本板的实铜坐标。"""
    from ..readback import inspect_copy, rule_evidence

    with TemporaryDirectory(prefix="classic-pour-") as tmp:
        directory = Path(tmp) / "copy"
        directory.mkdir()
        index = write_project(directory, plan, cu)
        expected = dict(
            identity(plan),
            name=index.stem,
            parts=len(plan["board"]["parts"]),
            routed=True,
            buildCopper=True,
            captureRules=True,
        )
        try:
            response = inspect_copy(exe, index, expected)
            rule_evidence(plan, response)
            check_channels(plan, response)
            after = response["after"]
            if response["schIssues"] or response["overlaps"]:
                raise Conflict("CLASSIC_SOURCE", "原理图存在规则违规或符号重叠。")
            if after["state"] != "passed" or after["count"] or after["rats"] or after["violations"]:
                raise Conflict("ROUTE_DRC", "原生重铺存在违规或飞线。", result=after)
            if after.get("saved") is not True:
                raise Conflict("ROUTE_SAVE", "原生重铺副本保存失败。")
            return read_fill(index, expected["pcb"])
        except Conflict:
            raise
        except (LookupError, ValueError, TypeError, AttributeError) as exc:
            raise Conflict("ROUTE_FILL", "原生回读结果或地铜记录不完整。") from exc


def check_copper(plan, cu):
    """实铜复核覆盖全体网络，同时检查 USB 主干从 Type-C 焊盘到 MCU 是否共用连续参考地。"""
    validate, planes, usb_return, _ = geometry_tools()
    ground = planes(cu["filled"])
    info = validate(plan, cu, ground=ground)
    info["usb_reference"] = usb_return(cu, ground)
    if any(row["gap_mm"] for row in info["usb_reference"].values()):
        raise Conflict("USB_RETURN", "USB 主干底层地铜不连续。", detail=info["usb_reference"])
    info["ground_vias"] = sum(n == "GND" for n, *_ in cu["vias"])
    return info


def strategies(plan):
    """每次重试保持板框与电气规则不变。窄板允许在重新寻路前预留晶振外壳的地孔。"""
    narrow = plan["target"] == C8.name and plan["board"]["row_pitch_mm"] == 15.24
    seeds = (13, 7, 31, 59, 97) if plan["target"] == C8.name and not narrow else (7, 13, 31, 59, 97)
    options = [(seed, False) for seed in seeds]
    if narrow:
        options.insert(1, (13, True))
        options.extend([(7, True), (31, True), (59, True)])
    return options


def restore(plan, route):
    """从规范布局和已保存的网格解重建导线及地孔；不执行结果目录中的任何脚本。"""
    _, _, _, stitch = geometry_tools()
    keys = {"seed", "crystal_via", "paths", "filled"}
    if (
        not isinstance(route, dict)
        or set(route) not in (keys, keys | {"revision"})
        or ("revision" in route and (type(route["revision"]) is not int or route["revision"] not in (2, 3, 4)))
        or type(route["seed"]) is not int
        or type(route["crystal_via"]) is not bool
        or (route["seed"], route["crystal_via"]) not in strategies(plan)
        or not isinstance(route["paths"], list)
        or not all(isinstance(r, str) for r in route["paths"])
    ):
        raise Conflict("ROUTE_DATA", "缺少网格路径、种子或地铜。")
    model = Fanout(plan, crystal_via=route["crystal_via"], revision=route.get("revision", 1))
    cu = stitch(plan, paths(model, route["paths"]))
    cu["filled"] = route["filled"]
    return cu, check_copper(plan, cu)


def finish(plan, cu, exe):
    """每个候选在自己的原生副本中重铺。初解和改良解共享同一套验收条件。"""
    from .policy import classic
    from ..rules import RULES

    progress("pour", "在独立副本中重铺双面地铜，检查有效规则、飞线和 DRC")
    try:
        cu["filled"] = pour(plan, cu, exe)
    except Conflict as exc:
        # 只重试明确的 invoke 超时。重建临时工程，不把可能已部分保存的副本带到下一次。
        if exc.issue["code"] != "INVOKE_TIMEOUT":
            raise
        cu["filled"] = pour(plan, cu, exe)
        cu["timeout_retries"] = 1
    check_copper(plan, cu)
    geometry = classic(plan, cu)
    failed = [dict(row, action=RULES[row["id"]][2]) for row in geometry if row["status"] == "fail"]
    if failed:
        raise Conflict("DESIGN_CHECK", "实铜未满足画板要求。", checks=failed)
    return geometry


def route_board(plan, exe, *, search="balanced", report=None):
    """按不同顺序协商冲突，固定使用相同线宽、孔径、板边与 DRC 规则。失败时不写交付目录。"""
    _, _, _, stitch = geometry_tools()
    from .optimize import REJECT, select
    from ..rules import RULES

    if search not in ("balanced", "thorough", "first"):
        raise Conflict("ROUTE_STRATEGY", "未知布线策略。")
    retries = []
    for seed, crystal_via in strategies(plan):
        try:
            model = Fanout(plan, crystal_via=crystal_via)
            progress("route", f"按焊盘与禁区协商通道，尝试第 {len(retries)+1} 组网序")
            rows = solve(model, seed)
            cu = stitch(plan, paths(model, rows), preflight=True)
            geometry = finish(plan, cu, exe)
        except Conflict as exc:
            if exc.issue["code"] not in REJECT:
                raise
            # 仅保留几何、网络及原生错误计数，避免把外部命令日志或机器路径放进工程。
            evidence = {k: exc.issue[k] for k in ("locations", "collisions", "groups", "checks", "detail", "result")
                        if k in exc.issue and isinstance(exc.issue[k], (list, dict))}
            if exc.issue["code"] == "COPPER_NOTCH":
                evidence.update(id="EDGE_ANGLE", action=RULES["EDGE_ANGLE"][2])
            retries.append({"seed": seed, "crystal_via": crystal_via, "code": exc.issue["code"], **evidence})
            continue
        plan["routing"] = {
            "revision": model.revision, "seed": seed, "crystal_via": crystal_via,
            "paths": rows, "filled": cu["filled"],
        }
        cu, geometry = select(plan, cu, geometry, exe, search, report if report is not None else {})
        return cu, retries, geometry
    raise Conflict("CLASSIC_UNROUTED", "该尺寸未找到满足原规则的完整解，未输出工程。", attempts=retries)
