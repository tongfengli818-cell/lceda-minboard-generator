# MinBoard 1.0.0 目标验收表

#嘉立创EDA AI生态热身赛

[演示视频与双面样板](https://tongfengli818-cell.github.io/lceda-minboard-generator/) · [安装与使用](guide.md) · [测试脚本](../examples/acceptance.py) · [六例实际读数和文件摘要](cases-v1.json) · [布线改进与未采纳的方案](benchmark.md) · [Codex 调用复核及 PC0 对照](agent-run.md)

## 交付范围

适用于 STM32F103C8T6（LQFP48）与 STM32F103R8T6（LQFP64）。在 Windows、Python 3.12.14、PowerShell 7.7、嘉立创 EDA 专业版 4.1.148.7025a4ca 下，使用从 [ffd3e04](https://github.com/tongfengli818-cell/lceda-minboard-generator/commit/ffd3e0477f7754699b83a0e10b0615aac523eb03) 解压的源码复跑，Shapely 2.2.0、NumPy 2.5.5。视频为本机操作实录剪辑，包含生成、迁移、异常与修正，略去部分计算等待。原理图和 PCB 图片由 EasyEDA Viewer 读取本次工程导出，翻面视图使用同批制造层、丝印和钻孔。

| 目标 | 通过条件 | 本次核验和证据 |
|---|---|---|
| 只选型号和尺寸即可生成 | 保持指定板框，原理图、封装与 PCB 在同一原生工程，网表及物理焊盘吻合 | C8 60 × 27.94 mm，[原生记录](demo/c8/verification.json)。R8 80 × 35.56 mm，[原生记录](demo/r8/verification.json) |
| 允许调整关键接口 | 改供电针序和板边、SWD 针数与 GPIO 顺序后，原理图和实际焊盘都按配置更新 | J1.1 为 GND，J2 变四针。检查 [J3.4 与 U1.43 的 SDA](demo/custom/nets.csv) 和 [11 网制造检查](demo/custom/manufacturing-check.json) |
| 参考图换封装 | 实际读取图页，核对完整目标脚表，给出逐脚变化和无法保留项，源工程不得被改写 | R8 → C8，PA13 从 46 到 34，PA14 从 49 到 37。[迁移表](demo/migration/pin-map.csv)及[图页来源与实读](demo/migration/verification.json) |
| 外围变化可人工复核 | 按电源脚数调整去耦，改值应用前核对原值并保留原因 | 移除 C4。C5 从 4.7 µF 改为 10 µF 是示例，须人工复核。[变更表](demo/migration/peripheral-review.csv) |
| 不把错接、碰撞当成成功 | 非零退出，说明冲突位置或具体脚号，不写结果目录 | 两个拒绝案例均返回 2。[错误对象](cases-v1.json) |
| 布线、覆铜与 DRC | 初开及再次重铺后均 0 飞线、PCB DRC 0 项，原理图检查零项。生效规则保持不变 | 完整复跑 4 个成板案例通过。另有 [12 组可调板尺寸原生结果](benchmark.json)，其中 1 种板框与六例重合 |
| 制造层能追溯到 PCB | 核对每份制造包和 PCB 指纹，实铜中无异网短路、断开或未连通的铜 | [C8](demo/c8/manufacturing-check.json) · [R8](demo/r8/manufacturing-check.json) · [迁移](demo/migration/manufacturing-check.json) · [接口定制](demo/custom/manufacturing-check.json) |
| 人与 Agent 共用 | 工作台调用同一生成器，CLI 的结果为 UTF-8 JSON，提供错误码和独立审计入口 | OpenAI Codex 参与开发与调用验证。没有接入其他模型服务，运行工具无需在线推理 |

## 从空目录复跑

进入解压后的仓库根目录，用 `pwsh -File .\Setup-MinBoard.ps1` 准备环境。用已有 Python 3.10+ 运行快速模式时可跳过安装。每次指定新的输出目录。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m minboard doctor --json
& $py examples/acceptance.py --out outputs/quick
& $py examples/acceptance.py --out outputs/full --native
& $py -m minboard.audit outputs/full/migrated-c8
& $py -m minboard.readback outputs/full/classic-c8
& $py -m unittest discover -s tests -t . -v
```

快速模式成功时返回 `ok=true`、`cases=5`、`native=false`，前三个成功工程均为预布局，无 DRC 结论。完整模式返回 `ok=true`、`cases=6`、`native=true`。上面两个故意拒绝的子命令应失败，测试脚本只有在正确拦截后才继续。本次复验额外指定了 `--viewer-export`，不传此选项可跳过 PNG 导出。

| 运行顺序 | 输入 | 实测结果 |
|---|---|---|
| `no-space` | C8 12 × 12 mm | `FIXED_OVERLAP`。J1 中心 (6, 2.27) mm，与 U1 的间隔不足 0.35 mm |
| `missing-io` | [必须保留 PC0](../examples/r8-require-pc0.json) | `SIGNAL_UNAVAILABLE`。C8 未引出 PC0，8 脚是 VSSA |
| `reference-r8` | R8 30 × 40 mm | 15 个器件，96 个编号焊盘，50 个有网，9 网 |
| `migrated-c8` | 上一步的 `MCU.esch2`、[脚表](../examples/pins-c8.csv)、[规则](../examples/c8-peripheral-rules.json) | 14 个器件，78 个编号焊盘，46 个有网，9 网。迁移前后源工程的所有文件摘要相同 |
| `interfaces-c8` | [四针 SWD 和四路 GPIO](../examples/c8-interfaces.json)，32.75 × 42.22 mm | 14 个器件，79 个编号焊盘，49 个有网，11 网。第一次重铺有 1 条飞线，定位 C1.2 并补同网短线后重铺，成品复核为 0 |
| `classic-c8` | C8 Classic 60 × 27.94 mm | 37 个器件，185 个编号焊盘，182 个有网，51 网。非地孔 24 个，转弯 171 → 166 |

视频中的工作台“封装迁移”用内置 R8 JSON。上述测试脚本直接读取新生成的 R8 原理图，两条途径分别运行。下载实录中的三个工程包后解压，独立运行 `minboard.audit` 均通过。把这些工程分别与命令行生成结果对照，原理图与 PCB 文件摘要相同，正反面制造层图形一致。不同时间导出的 Gerber 头信息和光圈编号可能变化，不能要求两次 ZIP 的哈希相同。对照的是每次工程与自己的制造包，以及实际用到的铜层、丝印、阻焊图形和钻孔。

## 当前限制

- 本轮自动测试 172 项通过。自动测试、原生重开检查和硬件试验分开记录。工作台及演示页只提供软件验证结果。
- 仅支持上述两种芯片、指定的单页参考模板、目标脚表与有限的阻容调整。可调范围内也要通过实际求解。外部电源为 3.3 V 的核心板与带 Type-C 的 Classic 使用不同电路。
- 几何连通、原生 DRC 与覆盖比例不能证明已经能批量生产。尚未验证物料采购、实际装配、上电、USB 信号质量、晶体起振或 EMC。
- 保存或编辑工程后请重新检查。工具按已核对的客户端输出和规则工作，遇到版本不符应先比对规则。[早期验证记录](previous-acceptance.md)保留独立版本和当时的结论。
