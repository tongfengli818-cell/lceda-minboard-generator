# 在 CLI 中复用画板约束

在生成器目录运行。可调 Classic 的布局、走线和实铜核查直接执行这里的规则。调用方不需要分析图片。PowerShell 入口与生成器共用 Python 环境，也可执行等价的 Python 命令。安装条件见 [Classic 可调版](classic-auto.md)。

```powershell
pwsh -NoProfile -File .\Get-BoardRules.ps1 list
pwsh -NoProfile -File .\Get-BoardRules.ps1 plan -Chip R8 -Size 80x35.56
pwsh -NoProfile -File .\Get-BoardRules.ps1 probe .\examples\rules-probe.json
pwsh -NoProfile -File .\Get-BoardRules.ps1 probe .\examples\pad-entry.json -SuggestTrack 0
pwsh -NoProfile -File .\New-Classic.ps1 C8 60x27.94 -Out outputs/demo
pwsh -NoProfile -File .\Get-BoardRules.ps1 check outputs/demo
pwsh -NoProfile -File .\Get-BoardRules.ps1 check outputs/demo -Native
```

```console
python -m minboard rules list
python -m minboard rules plan --chip R8 --size 80x35.56
python -m minboard rules probe examples/rules-probe.json
python -m minboard rules probe examples/pad-entry.json --suggest-track 0
python -m minboard rules check outputs/demo
python -m minboard rules check outputs/demo --native
```

## 调用方如何决策

标准输出是单行 UTF-8 JSON。画板检查的版本字段为 `minboard.rules/v1`。成功退出码为 0，检查不通过或输入错误为 2，文件读写错误为 3。无输出、进程失败、未知版本或字段缺失均需停止。处理完整工程时还需断言 `native_passed == true`。以下代码在生成器目录用工程副本复验，不信任结果目录内旧的验收记录。

```python
import json
import subprocess
import sys

def accept(folder):
    cmd = [sys.executable, "-m", "minboard", "rules", "check", str(folder), "--native"]
    process = subprocess.run(cmd, capture_output=True, timeout=300, check=False)
    result = json.loads(process.stdout)
    if (process.returncode != 0 or result.get("schema") != "minboard.rules/v1"
            or result.get("native_passed") is not True):
        raise RuntimeError(result.get("error") or [c for c in result["checks"] if c["status"] != "pass"])
    return result["pcb_sha256"]
```

| 操作 | 输入与结果 | 边界 |
|---|---|---|
| `list` | 型号、尺寸、规则 ID、适用范围、动作码、示例参数和 `probe_schema` 输入约束 | 无需启动客户端 |
| `plan` | 已计算的器件位置、针序、实际封装的预接连线、孔和去耦回流预留带 | 仍需寻路，不是验收 |
| `probe` | 文件或标准输入 `-` 中的一段双层板毫米几何 | 仅核对输入范围内的关系，不修改板，不启动 EDA |
| `probe --suggest-track 0` | 检查原输入，并只对第 0 条线的入盘锐角试算修整 | 原问题仍返回 2。候选补丁只在局部复检通过时提供 |
| `check` | 含 plan.json 的整个生成目录。校验设计流和可重算路径后读取已存铜面 | 当前未跑的原生项为 `not_run` |
| `check --native` | 在离线副本重开，核对两端网表、物理焊盘、规则及重铺结果 | 仅适用未修改的自动生成件，手改后应在专业版以新工程复查 |

正常生成的 `design-check.json` 含每项 `id`、`status`、`measured` 和 `issues`。若一条检查失败，读取 `action`、`objects`、`net`、`xy_mm` 或两段铜边坐标 `edges_mm`。错误对象 `error.code` 说明为何没能完成检查。`CLASSIC_UNROUTED` 还带每次尝试的 `attempts`。引擎仅尝试调整入盘、分支或搜索顺序，保留机械位置、封装、孔径和原生规则。没有可行解时不交付工程，不要把跳过检查当成成功。

## 约束如何参与生成

| 规则 | 判断及纠正 |
|---|---|
| `GPIO_HEADERS` | 由芯片功能表和实际脚号逐端比对，保持 2.54 mm 孔距与整步排距。调试、时钟和跳帽复用在 plan 的 pin_map 中列出 |
| `COPPER_GAP`、`VIA_PAD` | 逐面量实际铜边，包含斜线、转角、孔环和旋转焊盘。用实际半径计算圆端、过孔与焊盘距离，避免用弦代替弧造成误判。同网也不允许盘中孔。`closest` 为空表示在 `search_radius_mm` 内没有该类对象对 |
| `EDGE_ANGLE` | 同网络同面焊盘、孔环与走线取并集，检查外部夹角。允许约 0.1° 的圆弧离散误差。先尝试圆盘径向、矩形直边入盘，在三岔前留直段。不得挪动分支中心、删掉连接或侵入受保护通道 |
| `GROUP_LAYER`、`USB_TRUNKS` | 按实际封装顺序将一组长 GPIO 和 SWD 置于顶层。单独验 USB 两主干的同层、宽度和最小中心距。Type-C 同名脚的局部换位另计 |
| `SOLID_RETURN` | 从参考面扣去空洞、钻孔，两条主干的整个迹线宽度均需落在同一片实铜上。没有用总铺铜面积代替参考连续性 |
| `BRANCH_VIA` | PD1 去背面焊点的孔心落在现有主干上，底层支路从同一孔心引出 |
| `DECOUPLING_RETURN`、`GROUND_CONTACT` | 分组检查 VSS 孔壁到去耦负端的底层直达路径，检查各 SMD 地焊盘与同面地铜接触。另做含 GND 的全网连通检查 |
| `R02_RULES`、`NATIVE_DRC` | 比对生效配置、逐网分配、网络对和区域例外，要求初开和重铺后均无原生违规与飞线 |

## 让模型从失败位置拿到可复算的候选走线

[PB1 的实际局部输入](../examples/pad-entry.json)来自一块 69.419 × 24.731 mm 的 C8 调试板。排针 P1.14 入口有 88.57° 的锐角，旁边有 PB0 走线和 PB2 过孔。指定 `-SuggestTrack 0` 时，CLI 调用生成器使用的入盘修整算法，只尝试改变 T0 折点。补丁的第一步用 `test` 保护原输入，第二步 `replace` 给出可重算的点列。不能忽略邻线、钻孔和保护区，也不能把样例的数值当作其他板的工艺要求。

```python
# 可在 generator 目录直接运行。全程通过标准输入输出，不写入工程。
import copy
import json
from pathlib import Path
import subprocess
import sys

def probe(data, *extra):
    result = subprocess.run(
        [sys.executable, "-m", "minboard", "rules", "probe", "-", *extra],
        input=json.dumps(data).encode("utf-8"), capture_output=True, timeout=60)
    response = json.loads(result.stdout)
    if response.get("schema") != "minboard.rules/v1" or response.get("stage") != "probe":
        raise RuntimeError(response.get("error", "unsupported"))
    return result.returncode, response

data = json.loads(Path("examples/pad-entry.json").read_bytes())
code, original = probe(data, "--suggest-track", "0")
proposal = original.get("suggestion", {})
if code != 2 or original["failed"] != ["EDGE_ANGLE"] or proposal.get("status") != "local_pass":
    raise RuntimeError(original)
guard, change = proposal["patch"]
if (guard != {"op": "test", "path": "", "value": data}
        or change["op"] != "replace" or change["path"] != "/tracks/0/points_mm"):
    raise RuntimeError("input or target changed")
trial = copy.deepcopy(data)
trial["tracks"][0]["points_mm"] = change["value"]
code, verified = probe(trial)
if code or not verified["ok"] or verified["native_passed"] or verified["checks"] != proposal["checks"]:
    raise RuntimeError(verified)
print(json.dumps({"candidate_mm": change["value"], "not_run": verified["not_run"]}))
```

`no_matching_notch` 表示这条指定走线没有相关缺口，`no_solution` 表示候选未能满足已输入的条件。这两种情况均不返回补丁。局部通过还须回到整板核对未输入的邻近铜、禁布、机械、网络、回流和原生规则。CLI 不将局部补丁直接写回工程。

## 用局部数据检查其他布局

结构约束见 [JSON Schema](../minboard/probe.schema.json)，`list` 返回同一份内容，字段检查也从这份定义取得。索引范围、孔径小于孔环外径、铜区有效性等关系另由代码核算。

[可直接运行的输入](../examples/rules-probe.json)只用几何关系和调用者指定的净距。`units` 固定为 mm，`min_gap_mm` 为异网铜边净距，`via_pad_mm` 为同网孔环到焊盘或另一孔环的净距。两项都须为正数。顶层为 1、底层为 2、通孔焊盘用 3 和 `drill_mm`。`T0`、`V0`、`P0` 分别为输入数组中从 0 起的走线、过孔、焊盘，整板报告中的焊盘改用实际位号和针号。

- 走线按中心点列与铜宽输入，焊盘支持 `rect` 和 `circle`。旋转角以度为单位，通孔为圆孔。
- `group` 指定只能走一面的网络。`branch` 给出主干、换层孔、对面支路的数组下标。`reference` 只接受已经求出的参考铜区及其孔洞。省略可选关系即不检查该项。
- 试把示例内过孔坐标改为 `[2, 0.19]`。再次运行会得到 `BRANCH_VIA` 及孔心离轴距离。只改 `min_gap_mm` 为 `0.298`，直段仍有 0.30 mm 净距，45° 段则会报 `COPPER_GAP`。
- 不同板的线宽、孔径、阻抗、叠层和机械限制不能直接套用本板。局部检查不解析整份第三方工程，不证明连通、阻抗、时序或量产可靠性。

[动作及命令](../minboard/rules.py) · [公共几何检查](../minboard/trace_rules.py) · [自动修整](../minboard/pill/landing.py) · [Classic 实铜复核](../minboard/pill/policy.py) · [故障注入](../tests/test_board_rules.py)
