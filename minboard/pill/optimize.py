"""先保留已通过的完整解，再分别尝试组内换序、换起点和局部拉直。

优化只替换当前设计的网格路径。预测地铜用于减少上机次数，不能用来判定候选过关。
所有接受的走法都要在原电气规则下重新铺铜，并与起始解逐项比较。
"""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256

from ..chips import Conflict
from ..progress import progress
from .autoroute import Fanout, bundles, paths, solve
from .constraints import TRACK_MM
from .quality import changes, measure
from .stitch import stitch

# 这些是特定走法的失败。客户端、导入、配置或网表故障不能按普通候选淘汰处理。
REJECT = {"ROUTE_SEARCH", "COPPER_CLEARANCE", "COPPER_OPEN", "COPPER_NOTCH",
          "DESIGN_CHECK", "USB_RETURN", "ROUTE_DRC"}


def signature(rows):
    return sha256("\n".join(rows).encode("ascii")).hexdigest()


def split_rows(rows):
    groups = defaultdict(list)
    for line in rows:
        groups[line.split()[0]].append(line)
    return groups


def preserve(start, candidate, old, new):
    """找出虽能接通却局部绕长或失去大段参考地的支路，按完整网络回退，不能拆掉分支。

    0.32 mm 相当于两根普通信号线的宽度，只作尝试撤回的尺度。撤回后重新算所有铜边，
    不能假设两个可行解逐网剪接后还是可行解，也不能忽略排针与其他器件的支路。
    """
    source, trial = split_rows(start), split_rows(candidate)
    if source.keys() != trial.keys():
        raise Conflict("ROUTE_DATA", "优化前后待布网络集合不一致。")
    result = []
    for name, original in source.items():
        a, b = old[name], new[name]
        shadow = (b["exposed_mm"] - b["covered_mm"]) - (a["exposed_mm"] - a["covered_mm"])
        longer = b["length_mm"] > a["length_mm"] and b["vias"] >= a["vias"]
        exposed = shadow > max(2 * TRACK_MM, 0.04 * a["exposed_mm"])
        more_back = b["bottom_mm"] > a["bottom_mm"] and b["vias"] >= a["vias"]
        result.extend(original if longer or exposed or more_back else trial[name])
    return result


@dataclass
class Option:
    tag: str
    rows: list
    copper: dict
    estimate: dict
    log: dict


def preference(total):
    """所有候选先过独立的硬门槛，合格者优先少孔、保地，再少折少绕。"""
    return (total["vias"], -total["support_pct"], total["bends"], total["bottom_mm"], total["length_mm"])


def select(plan, initial, checks, exe, search, report):
    """最多对两份候选做额外原生重铺。网络、焊盘、板框、线宽和布线种子与起始解相同。"""
    from .dynamic import finish

    route = plan["routing"]
    start = route["paths"]
    seed = route["seed"]
    crystal = route["crystal_via"]
    baseline = measure(plan, initial)
    initial_id = signature(start)
    summary = baseline["total"]
    trials = []
    model = Fanout(plan, crystal_via=crystal)
    report.update(schema=1, search=search, seed=seed, groups=list(bundles(model)), baseline=summary,
                  baseline_sha256=initial_id, baseline_net=baseline["net"], selected="initial",
                  paths_sha256=initial_id, trials=trials,
                  quality=baseline)
    if initial.get("timeout_retries"):
        report["initial_timeout_retries"] = initial["timeout_retries"]
    if search == "first":
        return initial, checks

    options, seen = [], {initial_id}

    def proposal(tag, effort, rows=None):
        item = {"method": tag}
        trials.append(item)
        try:
            fresh = Fanout(plan, crystal_via=crystal)
            if rows is None:
                rows = solve(fresh, seed, start=start, effort=effort)
            digest = signature(rows)
            item["paths_sha256"] = digest
            if digest in seen:
                item["status"] = "duplicate"
                return None
            seen.add(digest)
            forecast = {}
            cu = stitch(plan, paths(fresh, rows), preflight=True, prediction=forecast)
            estimate = measure(plan, cu, ground=forecast)
            item.update(status="predicted", estimate=estimate["total"])
            option = Option(tag, rows, cu, estimate, item)
            ok, why = changes(summary, estimate["total"])
            # 长度、弯、孔由实际图元决定，不会因重铺而改善。参考地预估则留出测量误差。
            if ok or (why == ["support_pct"] and estimate["total"]["support_pct"] >= summary["support_pct"] - .1):
                options.append(option)
            else:
                item.update(status="screened_out", reason=why)
            return option
        except Conflict as exc:
            if exc.issue["code"] not in REJECT:
                raise
            item.update(status="invalid", code=exc.issue["code"])
            return None

    progress("optimize", "保留首个合格解，比较成组出线、支路换序和背面参考地")
    for effort, tag in ((1, "ordered"), (2, "plane")):
        candidate = proposal(tag, effort)
        if candidate is None:
            continue
        if candidate.log["status"] == "screened_out" or search == "thorough":
            merged = preserve(start, candidate.rows, baseline["net"], candidate.estimate["net"])
            proposal(tag + "_partial", effort, merged)
    if not options or search == "thorough":
        proposal("shorten", 0)

    best, chosen = summary, (initial, checks)
    limit = len(options) if search == "thorough" else 2
    for option in sorted(options, key=lambda x: preference(x.estimate["total"]))[:limit]:
        try:
            check = finish(plan, option.copper, exe)
            actual = measure(plan, option.copper)
        except Conflict as exc:
            if exc.issue["code"] not in REJECT:
                raise
            option.log.update(status="native_rejected", code=exc.issue["code"])
            continue
        total = actual["total"]
        if option.copper.get("timeout_retries"):
            option.log["timeout_retries"] = option.copper["timeout_retries"]
        option.log["measured"] = total
        ok, why = changes(summary, total)
        if not ok:
            option.log.update(status="regression", reason=why)
            continue
        option.log["status"] = "qualified"
        if preference(total) < preference(best):
            chosen = option.copper, check
            best = total
            report.update(selected=option.tag, paths_sha256=option.log["paths_sha256"], quality=actual)
            route.update(paths=option.rows, filled=option.copper["filled"])
        if search == "balanced":
            break
    return chosen
