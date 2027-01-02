# 用 Codex 调用 MinBoard 1.0.0

[实跑记录与文件指纹](agent/run.json) · [公开发行包](https://github.com/tongfengli818-cell/lceda-minboard-generator/releases/tag/v1.0.0) · [验收表](acceptance.md) · [工作台演示](https://tongfengli818-cell.github.io/lceda-minboard-generator/)

2027 年 1 月 2 日在 Windows 复跑。验证厂商为 **OpenAI**，宿主为 **Codex**，模型为 **GPT-6**。以宿主标明的型号为准，未获得更细的模型快照号。记录只覆盖这一个宿主。工程文件由本机 MinBoard 和嘉立创 EDA 专业版 CLI 生成，复现无需申请模型密钥或购买推理服务。

Codex 负责选择命令、读取退出码和 JSON、对照需求决定是否继续。引脚识别、铜边间距和原生 DRC 都由工具检查。下面给出可重复的任务描述和实际调用，省去本机绝对路径、会话信息和无关的命令日志。实测软件版本在 `run.json` 的 `environment` 字段。

## 先核对版本和验收用例

在 [v1.0.0 源码](https://github.com/tongfengli818-cell/lceda-minboard-generator/tree/81e1947a0372ef74aa41ebcb37173b59c19494b5) 根目录，根据[安装说明](guide.md)准备环境。以下示例用 PowerShell 7，输出目录必须是新的。此次只装基础依赖，未开启可选的 Viewer 导图。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -B -X utf8 -m minboard doctor --json
& $py -B -X utf8 examples/acceptance.py --out outputs/agent-quick
& $py -B -X utf8 examples/acceptance.py --out outputs/agent-native --native
```

| 检查 | 预期 | 实读 |
|---|---|---|
| 环境 | `ok=true` | Python 3.12.14，PowerShell 7.7.0，Shapely 2.2.0，NumPy 2.5.5，专业版 4.1.148.7025a4ca，MinBoard 1.0.0 |
| 快速 | `cases=5`，`native=false` | 3 个预布局，2 个按预期拦截。没有执行原生 DRC |
| 完整 | `cases=6`，`native=true` | 4 个工程的原理图检查、PCB 初开和重铺检查均为零项，飞线均为零。2 个反例返回指定错误，未留下半成品 |

完整模式的 6 条结果与[开启 Viewer 的记录](cases-v1.json)逐项相同，包括原理图和 PCB 文件摘要。两个反例分别是 12 × 12 mm 放不下接口和目标缺少 PC0。独立解压 GitHub 下载包后，另跑 `-m unittest discover -s tests -t . -v`，172 项通过。

## 保留 PC0 的分支判断

**复现任务**　在 25 × 40 mm 内保留 [PC0 和串口](../examples/r8-require-pc0.json)，先验证 C8 能否替代 R8。如果 C8 不支持 PC0，本例允许继续使用 R8。不得改用其他模拟输入，禁止丢掉串口或放大板框。若型号必须固定为 C8，到报错就应停止。

```powershell
$ref = "examples/r8-require-pc0.json"
& $py -B -X utf8 -m minboard --chip STM32F103C8T6 --size 25x40 --reference $ref --route --inspect -o outputs/pc0-c8
```

预期并实得退出码 2，`error.code=SIGNAL_UNAVAILABLE`。R8 的 U1.8 为 PC0。C8 封装没有引出 PC0，U1.8 已经是 VSSA，不能照抄脚号。此次没有生成 `outputs/pc0-c8`。查看 [错误数据](agent/run.json) 中的 `native.outcomes`。只有核明上述原因且本例允许保留 R8 后才继续。

```powershell
& $py -B -X utf8 -m minboard --chip STM32F103R8T6 --size 25x40 --reference $ref -o outputs/pc0-preview
& $py -B -X utf8 -m minboard --chip STM32F103R8T6 --size 25x40 --reference $ref --route --inspect --progress -o outputs/pc0-r8
& $py -B -X utf8 -m minboard.audit outputs/pc0-r8
```

先核实预布局。`ADC_IN10` 为 U1.8 到 J3.1，`UART_TX` 为 U1.42 到 J3.2，`UART_RX` 为 U1.43 到 J3.3。U1.12 接地。布线后应返回 `ok=true`、`stage=routed_core`、`routed=true`。实读 15 个器件，97 个编号焊盘，52 个有网，45 个按输入留空，10 个网络。初开和重铺均零飞线、PCB DRC 零项。原生制造包中开路、短路和浮铜均为零。

[查双面走线和丝印](https://tongfengli818-cell.github.io/lceda-minboard-generator/agent/inspection.html) · [逐脚核对](https://tongfengli818-cell.github.io/lceda-minboard-generator/agent/report.html) · [原生检查](agent/verification.json) · [制造检查](agent/manufacturing-check.json) · [分网读数](agent/routing-review.json)

这是完整六例之外的补充场景。默认布局中 C6 因空间不足隐藏了位号。`ADC_IN10` 总长 18.8642 mm，底层占 17.3485 mm，使用 1 个换层孔。通过 DRC 仍需要检查模拟输入周围的参考地。

## 让排针与走线一起参与选择

[同尺度看三版正反面，切换 PC0、SWDIO 与串口](https://tongfengli818-cell.github.io/lceda-minboard-generator/agent/compare.html)

这次允许 J2、J3 换板边。板框、芯片、阻容、电源口和针网保持一致。接口的物理位置改变后，工程会重新生成，原理图文件摘要可能变化。复核比较的是功能脚、实际网表和生效规则。外壳或线束已经定位时，保留机械约束，不运行这项试验。

1. [独立实验脚本](agent/explore.py)用 v1.0.0 的内核，先按排针间距在不同板边搜索 26 组。再围绕右侧 GPIO、上边 SWD，沿各自板边以半个孔距为步长试 66 组。没有导入走线或预存某个器件的绝对位置。
2. 统一用种子 7 预测地铜。92 个组合中 11 个首轮预测未连通。其余方案要求 PC0 全程在顶层且不变长，全板非地长度、底层占线、折点与过孔都不增加，地铜覆盖不下降。20 个通过预选。两次复跑的逐项预测相同。[查看预选数据](agent/forecast.json)。
3. 从通过的方案中分别取 PC0 覆盖率最高的一组，以及五根信号中最低覆盖率最高的一组。五根信号为 PC0、UART TX、UART RX、SWDIO 和 SWCLK。用实际下载的 v1.0.0 发行包重新执行完整生成。下表只用这两份工程与默认布局的**实铺读数**。

| 指标 | [A 默认](agent/routing-review.json) | [B 照顾 PC0](agent/analog/routing-review.json) | [C 兼顾五线](agent/balanced/routing-review.json) |
|---|---:|---:|---:|
| PC0 长度 / mm | 18.8642 | 18.7752 | 18.0089 |
| PC0 换层孔 | 1 | 0 | 0 |
| 全板非地转弯 | 26 | 18 | 18 |
| 非地孔 / 地孔 | 6 / 12 | 5 / 12 | 5 / 12 |
| 全板非地长度 / mm | 169.3973 | 159.1082 | 158.7511 |
| 其中底层 / mm | 70.1485 | 34.4810 | 33.3082 |
| 加权参考地覆盖 | 44.7560% | 66.0292% | 66.2590% |
| SWDIO 长度 / mm | 8.5255 | 18.0847 | 17.5669 |
| 首次打开、重铺后飞线与 DRC | [均为零](agent/verification.json) | [均为零](agent/analog/verification.json) | [均为零](agent/balanced/verification.json) |

如果外形允许且优先看这五个信号的整体表现，可先评估 C。如果要求 SWDIO 短，默认位置更有利。三版的复位线均须进一步复核回流。地铜覆盖按[测量代码](../minboard/pill/quality.py)计算，扣除本网络盘孔内线段，正面完整线宽落在钻后底层主地铜上才计入覆盖。这个指标不能证明实际回流阻抗或 ADC 噪声。尚未打样或上电。

### 复现两份换边工程

`explore.py` 和本页是 v1.0.0 发布后补充的独立样例。使用当前主分支的源码即可运行。若只用 GitHub Release 压缩包，可从本页下载 [B 配置](agent/analog/config.json) 和 [C 配置](agent/balanced/config.json)，存为 `outputs/port-options/analog.json` 和 `outputs/port-options/balanced.json`，直接执行后两条命令。基准工程沿用前一节的 `outputs/pc0-r8`。

```powershell
& $py -B -X utf8 -m docs.agent.explore --baseline outputs/pc0-r8 --out outputs/port-options
& $py -B -X utf8 -m minboard --chip STM32F103R8T6 --size 25x40 --reference $ref --config outputs/port-options/analog.json --route --inspect --progress -o outputs/pc0-analog
& $py -B -X utf8 -m minboard --chip STM32F103R8T6 --size 25x40 --reference $ref --config outputs/port-options/balanced.json --route --inspect --progress -o outputs/pc0-balanced
```

第一条返回 `predicted_only=true`，本次选中序号 30 和 49。后两条应各自返回 `stage=routed_core`，具体核验见 `verification.json` 和 `manufacturing-check.json`。这个实验显式要求接口可以移动，发行版日常生成时不会擅自改掉用户选定的板边。
