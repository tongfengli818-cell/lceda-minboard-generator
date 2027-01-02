"""用嘉立创 EDA 专业版在离线临时副本重开生成结果，核对板归属、通道、针网及 DRC。

只支持本工具未修改的单页输出。静态检查独立于客户端可用性。以下命令不写入用户工程，
不接管已打开的会话，也不以检查通过代替硬件验收。坐标由 mil 换算到 mm。
"""

import argparse
import base64
import binascii
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from math import dist
from pathlib import Path
from tempfile import TemporaryDirectory

from .audit import audit, one
from .chips import Conflict, chip
from .eda_cli import cli_version
from .eprj import compact, export, identity
from .pill.design import AUTO, CLASSIC, MINI, PROFILE, has_board_link, project_name


def require(condition, message):
    if not condition:
        raise Conflict("NATIVE_CHECK", message)


def prepare(source, scratch):
    """只取已识别的生成文件，重建比对后打开复本。不复制用户目录中的其他内容。"""
    data = json.loads((source / "plan.json").read_bytes())
    routed = data.get("profile") in (AUTO, CLASSIC, MINI, PROFILE)
    if data.get("profile") == AUTO:
        chip(data["target"])  # 先限制在目标料号内，再由它构造临时目录名。
    name = project_name(data) if routed else "MinBoard-" + chip(data["target"]).name
    require(has_board_link(data) if routed else data["schema"] == 3, "旧格式缺少工程关联，请重新生成到新目录。")
    copy = scratch / "copy"
    names = ["plan.json"] if routed else ["plan.json", "reference.json"]
    design = [name + ".eprj3", "sch/Main/Main.ecfg", "sch/Main/MCU.esch2", "pcb/Layout.epcb2"]
    for rel in names + [name + "/" + rel for rel in design]:
        original = source / rel
        require(original.resolve().is_relative_to(source.resolve()), "文件指向输出目录以外。")
        dest = copy / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(original.read_bytes())
    static = audit(copy)
    plan = json.loads((copy / "plan.json").read_bytes())
    require(plan == data, "核对时输入发生变化。")
    index = copy / name / design[0]
    meta = json.loads(index.read_bytes())
    # 路由模板在 audit 内已整份复算。对可调整尺寸的预布局，再独立比对四个原生文件。
    if not routed:
        check = scratch / "reference"
        check.mkdir()
        recreated = export(check, plan)
        require(json.loads(recreated.read_bytes()) == meta, "工程索引不是当前版本的生成结果。")
        for rel in design[1:]:
            require((recreated.parent / rel).read_bytes() == (index.parent / rel).read_bytes(),
                    f"{rel} 已变动，请先核对改图内容。")
    expected = dict(identity(plan), name=name, parts=static["parts"], routed=routed or plan["board"]["routed"])
    if plan.get("profile") == AUTO:
        expected["captureRules"] = True
    return index, plan, expected


def call(exe, *args, timeout=60):
    """CLI 有两层状态。外层必须成功，子命令的业务字段由调用方继续核验。"""
    try:
        reply = subprocess.run([str(exe), *args], timeout=timeout, capture_output=True, check=False)
        result = json.loads(reply.stdout)
        if reply.returncode or not isinstance(result, dict) or result.get("ok") is not True:
            # 不回传客户端原始日志、工程绝对路径或会话参数。只把明确的调用超时归为可重试。
            error = result.get("error") if isinstance(result, dict) else None
            raw = error.get("code") if isinstance(error, dict) else None
            message = str(error.get("message", "")) if isinstance(error, dict) else str(error or "")
            if args[0] == "invoke" and (raw in ("TIMEOUT", "INVOKE_TIMEOUT", "E_TIMEOUT")
                                        or re.search(r"\btimed? ?out\b|超时", message, re.I)):
                raise Conflict("INVOKE_TIMEOUT", "专业版未在限时内完成调用。")
            code = raw if isinstance(raw, str) and re.fullmatch(r"[A-Z_0-9]{1,48}", raw) else None
            raise Conflict("NATIVE_CHECK", f"嘉立创 CLI 的 {args[0]} 执行失败。", client_code=code)
        return result["value"]
    except subprocess.TimeoutExpired as exc:
        raise Conflict("INVOKE_TIMEOUT" if args[0] == "invoke" else "CLI_READBACK",
                       f"专业版 {args[0]} 调用超时。") from exc
    except (OSError, ValueError, KeyError) as e:
        if isinstance(e, Conflict):
            raise
        raise Conflict("CLI_READBACK", f"无法取得 {args[0]} 结果，检查客户端及命令版本。") from e


def inspect_copy(exe, index, expected):
    """仅操作本次 CLI 创建、与副本路径一致的无头离线会话。异常也要释放已取得的会话。"""
    path = index.resolve()
    script = Path(__file__).with_name("readback.js").read_text(encoding="utf-8")
    target = path.parents[2] / "inspect.js"
    target.write_text(script.replace("__MINBOARD_INPUT__", compact(expected)), encoding="utf-8")
    reply = call(exe, "open", "--mode", "offline", "--headless", "--path", str(path))
    sid = reply.get("sessionId")
    require(isinstance(sid, str) and sid, "未返回有效会话标识。")
    sessions = call(exe, "session", "list")
    active = one((s for s in sessions if s["sessionId"] == sid), "本次会话")
    require(active["origin"] == "cli" and active["headless"] is True and active["mode"] == "OFFLINE"
            and Path(active["path"]).resolve() == path, "会话不属于本次副本，停止操作。")
    try:
        require(active["status"] == "alive", "本次离线会话未就绪。")
        return call(exe, "invoke", "--session", sid, "--code-file", str(target),
                    "--timeout", "120000", timeout=140)
    finally:
        closed = call(exe, "session", "close", "--session", sid)
        require(closed["sessionId"] == sid and closed["status"] == "closed", "未能确认本次会话已释放。")


def rule_evidence(plan, result):
    """核对 R02 实际生效的规则快照。包含开关、逐网分配、网络对和区域，绝不回写客户端。"""
    baseline = json.loads(Path(__file__).with_name("pill").joinpath("r02_rules.json").read_bytes())
    first = result.get("initialRules")

    def canonical(data):
        # 用 JSON 对比，避免 Python 把布尔开关和数值 0/1 视为同一个设置。
        return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

    require(isinstance(first, dict) and canonical(first) == canonical(result.get("finalRules")),
            "未取得完整生效规则，或重铺改变了规则。")
    for key in ("configuration", "pairs", "regions"):
        require(canonical(first.get(key)) == canonical(baseline[key]),
                f"生效规则 {key} 与 Classic R02 不一致，停止验收。请核对客户端版本和规则。")
    assignments = first.get("nets")
    nets = set(plan["board"]["nets"])
    require(isinstance(assignments, list) and len(assignments) == len(nets), "逐网规则数量与板上网络不符。")
    for row in assignments:
        name = row.get("name") if isinstance(row, dict) else None
        require(isinstance(name, str) and name in nets and canonical(row) == canonical(dict(baseline["net"], name=name)),
                f"网络 {name} 的规则丢失、重复或存在例外。")
        nets.remove(name)
    return dict(baseline=baseline["source"], unchanged_on_repour=True, default_nets=len(assignments),
                net_pair_overrides=0, region_overrides=0,
                configuration_sha256=hashlib.sha256(canonical(first["configuration"]).encode("utf-8")).hexdigest())


def compare(plan, ids, result):
    """比对两端原生网表及实际物理盘。端点一致与完成布线是两项不同的结论。"""
    board = plan["board"]
    parts = {part["ref"]: part for part in board["parts"]}
    pins = {f"{r}.{p['pad']}": p for r, obj in parts.items() for p in obj["pads"] if not p.get("npth")}
    expected = {k: p["net"] or "" for k, p in pins.items()}
    require(result["boards"] == [[ids["board"], ids["sch"], ids["pcb"], [ids["sheet"]]]]
            and result["fromSheet"] == result["fromPcb"] == ids["board"], "原理图和 PCB 不属于同一个板。")
    require(result["checked"] == len(parts) and result["skipped"] == result["overlaps"] == 0,
            "原理图器件覆盖不足或存在重叠。")
    require(result["schIssues"] == [], f"原理图检查有提示或错误 {result['schIssues'][:5]}。")
    channels = {}
    for side in ("sch", "pcb"):
        assigned, labels = {}, {}
        for item in result[side]:
            ref = item["ref"]
            require(ref in parts and ref not in labels and item["channel"], f"{side} 位号或通道错误 {ref}。")
            part = parts[ref]
            require(item["value"] == part["value"] and item["name"] == part["value"]
                    and item["fit"] == ("yes" if part.get("fit", True) else "no"),
                    f"{side} 的 {ref} 示值或装配属性不符。")
            labels[ref] = (item["channel"], item["device"], item["footprint"], item["unique"])
            for number, net in item["pins"]:
                if not number and side == "pcb" and net == "":
                    # Type-C 两个无编号定位孔可能在 PCB 网表中合并为一个空键，物理盘需另行计数。
                    continue
                tag = f"{ref}.{number}"
                require(tag not in assigned and tag in pins and expected[tag] == net, f"{side} 的 {tag} 接网不符。")
                assigned[tag] = net
        require(assigned == expected, f"{side} 原生网表不完整。")
        require(labels.keys() == parts.keys() and len({v[0] for v in labels.values()}) == len(parts),
                f"{side} 通道号重复或位号缺失。")
        channels[side] = labels
    require(channels["sch"] == channels["pcb"], "原理图与 PCB 通道号或器件身份不一致。")

    refs = {c["id"]: c["ref"] for c in result["refs"]}
    require(len(refs) == len(parts) == len(result["refs"]) and set(refs.values()) == parts.keys(),
            "PCB 器件记录不完整。")
    measured, errors = {}, []
    holes = Counter()
    for pad in result["pads"]:
        # 本工具的物理焊盘 ID 由 16 字符器件 ID 和封装内局部 ID 组成。
        ref = refs[pad["id"][:16]]
        n = pad["number"]
        if not n:
            require(not pad["net"], "无编号孔不应接网。")
            holes[ref] += 1
            continue
        tag = f"{ref}.{n}"
        require(tag not in measured and tag in pins and expected[tag] == pad["net"], f"物理焊盘 {tag} 接网不符。")
        measured[tag] = pad["net"]
        p = pins[tag]
        layer = 12 if p.get("drill") else parts[ref].get("layer", 1)
        require(pad["layer"] == layer, f"{tag} 实际焊盘层不符。")
        delta = dist((p["x"], p["y"]), (pad["x"] * 0.0254, pad["y"] * 0.0254))
        # 4.1.140 的 API 在 0.1 mil 量级舍入坐标，仅作数值容差，不修改设计规则。
        require(delta <= 0.003, f"{tag} 焊盘中心坐标不符。")
        errors.append(delta)
    require(measured == expected, "实际物理盘不完整。")
    require(holes == Counter(r for r, part in parts.items() for p in part["pads"] if p.get("npth")),
            "定位孔数量或归属不符。")
    before, after = result["before"], result["after"]
    linked = sum(bool(n) for n in expected.values())
    # 未布线预布局保留原生 DRC 未通过的结果。仅当全部问题均为预期的未连接才认可预布局回读。
    if ids["routed"]:
        for label, stage in (("初开", before), ("重铺后", after)):
            require(stage and stage["state"] == "passed" and stage["count"] == stage["rats"] == 0
                    and not stage["violations"], f"已布线模板{label}存在 DRC 问题或飞线。{str(stage)[:240]}")
    else:
        require(after is None and before["state"] == "failed" and before["count"] == linked
                and before["violations"] == ["No Connection"] * linked
                and before["rats"] == linked - len(board["nets"]), "预布局待布线清单与预期不符。")

    def summary(stage):
        return dict(drc=stage["state"], issues=stage["count"],
                    types=dict(Counter(stage["violations"])), ratlines=stage["rats"])

    mode = "placement"
    if ids["routed"]:
        mode = "routed_core" if plan.get("filled") else "routed_template"
    if plan.get("profile") == AUTO:
        mode = "routed_classic"
    checked = dict(ok=True, board_link=True, channels=len(parts), pins=len(pins), connected=linked,
                   nets=len(board["nets"]), max_delta_mm=round(max(errors), 6), schematic_issues=0,
                   stage=mode, pcb=summary(before), after_repour=summary(after) if after else None)
    if ids.get("captureRules"):
        checked["rules"] = rule_evidence(plan, result)
    return checked


def verify(folder, exe, *, artwork=None):
    """仅在调用超时且旧会话成功关闭后重试一次，从原工程重新创建独立副本。"""
    try:
        return _verify_once(folder, exe, artwork)
    except Conflict as exc:
        if exc.issue["code"] != "INVOKE_TIMEOUT":
            raise
    return dict(_verify_once(folder, exe, artwork), timeout_retries=1)


def _verify_once(folder, exe, artwork):
    """在系统临时目录中运行，不重写输入或在结果目录旁保存客户端缓存。"""
    with TemporaryDirectory(prefix="minboard-check-") as work:
        index, plan, expected = prepare(folder, Path(work))
        version = cli_version(exe)
        if artwork is not None:
            supported = plan.get("profile") == AUTO or (plan.get("sheet_revision") == 2 and plan["board"]["routed"])
            require(supported and type(artwork) is bytearray and not artwork,
                    "制造层回读需要可调 Classic 或新版已布线核心板及空的接收缓冲区。")
            expected["captureArtwork"] = True
            expected["captureRules"] = True
        result = inspect_copy(exe, index, expected)
        checked = {**compare(plan, expected, result), "client": version}
        if artwork is not None:
            raw = result.get("artwork")
            require(isinstance(raw, str) and 0 < len(raw) <= 12 << 20, "未返回完整的原生制造文件。")
            try:
                data = base64.b64decode(raw, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise Conflict("ARTWORK", "原生制造数据编码无效。") from exc
            require(data.startswith(b"PK\x03\x04"), "未返回原生 ZIP 文件。")
            artwork.extend(data)
        return checked


def main():
    parser = argparse.ArgumentParser(description="在临时副本中用嘉立创 EDA 离线回读未编辑的生成结果")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--eda", default="lceda-pro", help="专业版桌面客户端 CLI 路径")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        message = verify(args.folder, args.eda)
    except Conflict as err:
        message = {"ok": False, "error": err.issue}
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError):
        message = {"ok": False, "error": {"code": "READBACK_DATA", "message": "请核对工程文件、权限与客户端返回格式。"}}
    print(json.dumps(message, ensure_ascii=False))
    return 0 if message["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
