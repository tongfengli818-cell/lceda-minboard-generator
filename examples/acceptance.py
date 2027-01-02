"""参赛案例。每次只使用公开输入与新目录，独立运行 CLI，核对真实文件、返回值和拒绝行为。"""

import argparse
import csv
from hashlib import sha256
import json
import re
from pathlib import Path
import subprocess
import sys

EX = Path(__file__).resolve().parent
ROOT = EX.parent
C8, R8 = "STM32F103C8T6", "STM32F103R8T6"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run_cases(output, native, eda, viewer):
    """未指定 --native 时只测预布局和拒绝行为，不推断原生验收结果。"""
    output.mkdir(parents=True, exist_ok=False)
    passed = []

    def publish():
        report = dict(mode="native" if native else "placement", cases=passed)
        (output/"results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

    def case(name, model, size, *options, fail=None):
        print(f"检查 {name}  {model}  {size} mm", file=sys.stderr, flush=True)
        dest = output/name
        command = [sys.executable,"-B","-X","utf8","-m","minboard","--chip",model,"--size",size,
                   "--out",str(dest),*map(str,options)]
        if native and not fail:
            command.extend(["--eda",eda,"--progress"])
            if "--profile" not in options:
                command.extend(["--route","--inspect"])
            if viewer:
                command.extend(["--viewer-export",str(viewer)])
        proc = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, check=False)
        row = json.loads(proc.stdout)
        if fail:
            check(proc.returncode == 2 and row["ok"] is False and row["error"]["code"] == fail
                  and not dest.exists(), f"{name} 未按预期拒绝")
            passed.append(dict(case=name, rejected=fail, detail=row["error"]))
            return row["error"]
        check(proc.returncode == 0 and row["ok"] is True, f"{name} 失败 {row.get('error')}")
        index = dest/row["project"]
        check(index.is_file() and index.resolve().is_relative_to(dest), f"{name} 没有生成工程")
        plan = load(dest/"plan.json")
        verify = load(dest/"verification.json")
        check(plan["target"] == model and [float(n) for n in size.split("x")] == row["size_mm"],
              f"{name} 目标或板框不符")
        circuit, pcb = index.parent/"sch/Main/MCU.esch2",index.parent/"pcb/Layout.epcb2"
        result = dict(case=name, target=model, board_mm=row["size_mm"], stage=row["stage"],
                      schematic_sha256=digest(circuit), pcb_sha256=digest(pcb))
        if native:
            if viewer:
                check(verify["viewer_exported"] and all((dest/f).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
                      for f in ("schematic.png", "pcb.png")), f"{name} 缺少本轮 Viewer 导出图")
            read = verify["readback"]
            check(verify["format"]["executed"] and verify["format"]["files"]
                  and all(f["counts"]["error"] == f["counts"]["warning"] == 0
                  for f in verify["format"]["files"]), f"{name} 原生格式检查有异常")
            check(read["ok"] and read["board_link"] and read["schematic_issues"] == 0
                  and read["rules"]["unchanged_on_repour"], f"{name} 规则或图板共用关系异常")
            for stage in (read["pcb"], read["after_repour"]):
                check(stage["drc"] == "passed" and stage["issues"] == stage["ratlines"] == 0,
                      f"{name} 原生 DRC 或飞线不为零")
            fab = load(dest/"manufacturing-check.json")
            check(fab["pcb_sha256"] == result["pcb_sha256"] and fab["gerber_sha256"] == digest(dest/"gerber.zip")
                  and fab["inspection_sha256"] == digest(dest/"inspection.html"), f"{name} 文件并非同版")
            cu = fab["connectivity"]
            check(cu["opens"] == cu["shorts"] == cu["floating"] == 0 and cu["nets"] == read["nets"]
                  and cu["numbered_pads"] == read["pins"], f"{name} 钻后实铜有异常")
            result.update(client=read["client"], first=read["pcb"], repoured=read["after_repour"],
                          connectivity=cu, route=verify["routing_review"]["total"])
        else:
            check(not verify["drc"] and not row["routed"], "预布局被误报为已验收")
        # 联查页随板型切换证据入口，下载解压后所有相对链接也应能打开。
        for page in dest.glob("*.html"):
            for href in re.findall(r'href="([^"]+)"', page.read_text(encoding="utf-8")):
                if not href.startswith(("#", "https://")):
                    linked = (dest / href.split("#", 1)[0]).resolve()
                    check(linked.is_relative_to(dest) and linked.is_file(), f"{page.name} 缺少同目录附件 {href}")
        passed.append(result)
        return circuit, index, plan

    # 两个反例先跑，均不能静默丢掉连接或创建半成品。
    conflict = case("no-space", C8, "12x12", fail="FIXED_OVERLAP")
    check((conflict["ref"],conflict["other"]) == ("J1","U1"), "没有定位到 J1 与 U1")
    missing = case("missing-io", C8, "25x40", "--reference",EX/"r8-require-pc0.json",fail="SIGNAL_UNAVAILABLE")
    check(missing["missing"][0]["signal"] == "PC0" and missing["missing"][0]["same_number_on_target"] == "VSSA",
          "没有说明同号脚冲突")
    source, original, _ = case("reference-r8",R8,"30x40")
    def snapshot():
        # 参考样例连同封装、图页、布局和验证记录一并留指纹，避免迁移时回写同目录文件。
        return {p.relative_to(original.parent.parent): digest(p)
                for p in original.parent.parent.rglob("*") if p.is_file()}

    old = snapshot()
    _, _, target = case("migrated-c8",C8,"25x40","--reference",source,"--target-pins",EX/"pins-c8.csv",
                        "--peripheral-rules",EX/"c8-peripheral-rules.json")
    check(snapshot() == old, "参考工程被改写")
    mapping = {q["signal"]:(q["from"],q["to"]) for q in target["changes"]}
    check(mapping["PA13"] == (46,34) and mapping["PA14"] == (49,37)
          and target["board"]["removed"] == ["C4"], "换封装结果与目标针表不一致")
    with (output/"migrated-c8/peripheral-review.csv").open(encoding="utf-8-sig") as f:
        rows = {r[0]:r for r in csv.reader(f)}
    check(rows["C5"][3] == "10uF" and rows["C5"][-1] == "请人工复核", "改值未标为待复核")
    _, _, custom = case("interfaces-c8",C8,"32.75x42.22","--config",EX/"c8-interfaces.json")
    netlist = custom["board"]["nets"]
    check("J2.5" not in netlist["NRST"] and netlist["SDA"] == ["U1.43", "J3.4"]
          and "J1.1" in netlist["GND"], "自定义接口未生效")
    if native:
        case("classic-c8",C8,"60x27.94","--profile","classic-auto")
    publish()
    return dict(ok=True, cases=len(passed), native=native, report=str(output/"results.json"))


def main(argv=None):
    p = argparse.ArgumentParser(description="在全新目录连续复演公开案例")
    p.add_argument("--out",type=Path,required=True,help="不存在的新目录")
    p.add_argument("--native",action="store_true",help="生成真实走线，调用本机 CLI 重开、重铺和检查制造层")
    p.add_argument("--eda",default="lceda-pro")
    p.add_argument("--viewer-export",type=Path,help="本机已核对的 Viewer scripts/export.mjs，可选")
    args = p.parse_args(argv)
    exe = str(Path(args.eda).resolve()) if Path(args.eda).is_file() else args.eda
    try:
        result = run_cases(args.out.resolve(), args.native, exe,
                           args.viewer_export.resolve() if args.viewer_export else None)
    except (ValueError, OSError, LookupError, TypeError) as exc:
        print(json.dumps(dict(ok=False, reason=str(exc)),ensure_ascii=False))
        return 2
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
