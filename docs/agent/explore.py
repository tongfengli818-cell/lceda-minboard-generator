"""MinBoard 1.0.0 复现实验。仅适用于随附的 PC0 + UART 核心板。

在源码根目录用 python -m docs.agent.explore 运行。需要默认布局已经通过原生重铺。
这里只预测板边选项，输出相对孔距的接口配置，不写入原始工程，也不替用户确定机械接口。
"""

import argparse
import hashlib
import json
from pathlib import Path

from minboard.chips import Conflict, chip
from minboard.configuration import prepare
from minboard.core_route import apply, as_copper_plan, decode, mark, request
from minboard.layout import PITCH
from minboard.pill.autoroute import run_search
from minboard.pill.quality import measure
from minboard.pill.stitch import stitch

PORTS = ("ADC_IN10", "UART_TX", "UART_RX", "SWCLK", "SWDIO")
REFERENCE = Path("examples/r8-require-pc0.json")


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as dest:
        json.dump(data, dest, ensure_ascii=False, indent=2, allow_nan=False)
        dest.write("\n")


def options(target, size, pin_count):
    """按排针中心和半孔距枚举。保留原针序、供电排针和五针 SWD，避开未授权的器件编辑。"""
    def spec(edge, half_steps):
        return {"edge": edge, "offset_mm": round(half_steps * PITCH / 2, 3)}

    def config(io, download):
        return {"schema": 1, "target": target, "gpio": io, "swd": download}

    # 第一轮换边，保留默认方向供对照。靠下的一侧留给供电，两个信号排针分边。
    for io in ("top", "left", "right"):
        for download in ("right", "top", "left"):
            if io == download:
                continue
            length = size[0] if io == "top" else size[1]
            for step in (0, -3, 3, -6, 6):
                if (abs(step) + pin_count) * PITCH < length:
                    yield config(spec(io, step), {"edge": download})

    # 针对本次试验表现较好的右侧 GPIO、上边 SWD，第二轮在两个方向上挪动半孔距。
    for swd in (2, 1, 3, 4, -1, -2):
        for gpio in (1, 2, 3, -1, -2, -3, 4, 0, 5, -4, -5):
            yield config(spec("right", gpio), spec("top", swd))


def predict(reference, target, size, config):
    """与发行版首轮一致。只用同一个搜索种子，对未通过预测铜形的试探不做可行性承诺。"""
    _, plan = prepare(reference, target, size, {"config": config})
    mark(plan)
    board = plan["board"]
    shaped = as_copper_plan(plan)
    seed = 7
    paths = run_search(board, request(shaped["board"], ground=False, reverse=False), seed, 84)
    copper = decode(board, paths, False)
    n = len(copper["vias"])
    plane = {}
    stitch(shaped, copper, preflight=True, prediction=plane)
    apply(plan, dict(version=1, seed=seed, ground=False, paths=paths,
                     stitches=[via[1:3] for via in copper["vias"][n:]]))
    return measure(shaped, copper, ground=plane)


def eligible(candidate, baseline):
    """PC0 必须留在顶层且不变长。再比较全板，保留不增加非地线长、底层占线、转弯或过孔的候选。"""
    now, before = candidate["total"], baseline["total"]
    analog = candidate["net"]["ADC_IN10"]
    return (not analog["vias"] and not analog["bottom_mm"]
            and analog["length_mm"] <= baseline["net"]["ADC_IN10"]["length_mm"]
            and now["support_pct"] >= before["support_pct"]
            and all(now[key] <= before[key] for key in ("length_mm", "bottom_mm", "bends", "vias")))


def check_base(root, reference):
    """只接受这个算例的默认布局，核对引脚、针网、尺寸、原生检查和 PCB 摘要。"""
    plan = load(root / "plan.json")
    ver = load(root / "verification.json")
    reports = load(root / "routing-review.json")
    board = plan["board"]
    size = board["width_mm"], board["height_mm"]
    target = chip(reference["chip"])
    _, expected = prepare(reference, target, size, {})
    native = ver["readback"]
    files = list(root.glob("*/pcb/Layout.epcb2"))
    if not (size == (25, 40) and plan["target"] == target.name and not plan.get("inputs")
            and board["nets"] == expected["board"]["nets"] and plan["pins"] == expected["pins"]
            and len(files) == 1 and hashlib.sha256(files[0].read_bytes()).hexdigest() == reports["pcb_sha256"]
            and ver["client_reopened"] and ver["native_netlist"] and ver["drc"] and native["ok"]
            and native["rules"]["unchanged_on_repour"] and not native["schematic_issues"]
            and all(native[key]["drc"] == "passed" and native[key]["issues"] == native[key]["ratlines"] == 0
                    for key in ("pcb", "after_repour"))):
        raise ValueError("请先完成默认位置的 PC0 样例并核对原生结果。")
    pins = next(p for p in board["parts"] if p["ref"] == "J3")["pads"]
    return target, size, len(pins), reports["quality"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    ref = load(REFERENCE)
    target, size, count, base = check_base(args.baseline, ref)
    if args.out.resolve().is_relative_to(args.baseline.resolve()):
        parser.error("请把结果放到基准工程之外。")
    args.out.mkdir(parents=True, exist_ok=False)
    rows, feasible = [], []
    for i, config in enumerate(options(target.name, size, count), 1):
        row = dict(index=i, config=config)
        rows.append(row)
        try:
            forecast = predict(ref, target, size, config)
        except Conflict as exc:
            if exc.issue["code"] not in ("COPPER_OPEN", "COPPER_CLEARANCE", "FIXED_OVERLAP", "ROUTE_SEARCH"):
                raise
            row["rejected"] = exc.issue["code"]
            continue
        coverage = {net: forecast["net"][net]["support_pct"] for net in PORTS}
        row.update(total=forecast["total"], adc=forecast["net"]["ADC_IN10"], coverage=coverage,
                   eligible=eligible(forecast, base))
        if row["eligible"]:
            feasible.append(row)
    save(args.out / "forecast.json", rows)
    if not feasible:
        raise SystemExit("没有符合筛选条件的候选。保留默认位置。")
    # 同分时沿用稳定枚举顺序。两个结果均须再用正常的 --route --inspect 生成和验证。
    chosen = {"analog": max(feasible, key=lambda r: r["coverage"]["ADC_IN10"]),
              "balanced": max(feasible, key=lambda r: min(r["coverage"].values()))}
    for label, row in chosen.items():
        save(args.out / (label + ".json"), row["config"])
    print(json.dumps({"predicted_only": True, "cases": len(rows), "eligible": len(feasible),
                      "picks": {k: v["index"] for k, v in chosen.items()}}))


if __name__ == "__main__":
    main()
