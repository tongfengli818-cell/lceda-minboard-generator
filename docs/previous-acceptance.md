# 基础迁移流程 · 历史验收表

这里保存 1304c91 的原始记录。请从 [当前目标验收表](acceptance.md) 查看 1.0 完整流程。

可调尺寸、双排针的 C8 / R8 工程请先看 [Classic R02 可调版及其原生验收](classic-auto.md)。[画板规则接口](board-rules.md)说明如何复现几何检查与原生复验。下面保留基础迁移流程在原版本上的实跑记录，表中预布局结论只针对当时的命令。

代码版本 [1304c91](https://github.com/tongfengli818-cell/lceda-minboard-generator/commit/1304c914292212a7b0779a264f4a8087c698e9e2) · 2026-12-27 UTC · Windows · Python 3.12.14 · 嘉立创 EDA 专业版 4.1.140.8cc86230

[安装和运行](../README.md) · [命令、退出码、原生文件 SHA-256 与回读数据](replay.json) · [输入约束](circuit.md) · [错误注入](checks.md)

## 目标和证据

| 工程目标 | 通过条件 | 本版实跑结果 | 对应案例 |
|---|---|---|---|
| 根据芯片和长宽起板 | 生成含板框、器件与针网的可编辑文件夹工程 | R8 为 30 × 40 mm，C8 为 25 × 40 mm。均完成原理图和 PCB 预布局，尚待布线 | 1、2 |
| 从参考电路迁移到另一封装 | 按信号保留共用引脚，按电源脚数量安排去耦 | SWDIO 46 → 34，SWCLK 49 → 37，UART_TX 42 → 30，UART_RX 43 → 31。VSSA 12 → 8。去掉第四对数字电源与 C4 | 1 |
| 判断何时不能复用 | 说明丢失功能或碰撞位置，不能输出错误工程 | PC0 缺失和 J1 / U1 冲突均返回 2，两个输出目录均未创建 | 3、4 |
| 接入嘉立创 EDA CLI | 检查文件，在独立离线会话验证两端网表和实际焊盘 | 五套原理图和 PCB 共十个文档均为 0 错误、0 警告。五组原生数据见下表 | 1、5 |
| 输出可检查的双排针板 | 37 路 GPIO 均有接点，固定板型初开和重铺后均无飞线、无 PCB DRC 违规 | Classic、Mini、Plus 均符合。引出脚的时钟、启动、调试等复用限制见各自 `index.html` | 5 |
| 可复跑且不改参考设计 | 比对四个工程文件和检查前后输入，回归正常与异常分支 | 四种入口生成的 C8 工程文件相同，逆向回到 R8 与原始样例一致。检查前后生成目录内容一致，71 项自动化测试通过 | 2、6 |

## 复现步骤

按 [README](../README.md) 取得代码并在仓库根目录打开终端。生成和静态复核只需 Python 3.10 或更高版本，无须安装第三方 Python 包。执行完整流程还需启动嘉立创 EDA 专业版桌面客户端，确保 `lceda-pro --help` 可用。若只验证基础功能，可删去 `--eda lceda-pro` 并跳过所有 `minboard.readback`，此时没有客户端验证结论。请在新目录复现，工具不会覆盖已有输出。

### 1．从实际原理图换封装

```powershell
python -m minboard --chip STM32F103R8T6 --size 30x40 --eda lceda-pro -o outputs/r8
python -m minboard --reference outputs/r8/MinBoard-STM32F103R8T6/sch/Main/MCU.esch2 --chip STM32F103C8T6 --size 25x40 --eda lceda-pro -o outputs/c8
python -m minboard.audit outputs/c8
python -m minboard.readback outputs/r8
python -m minboard.readback outputs/c8
```

打开 `outputs/c8/report.html`，搜索 `SW` 可看到两条调试线的新旧脚号。引脚表另存为 `pin-map.csv`。14 个器件、78 个物理焊盘，其中 46 个接入 9 个网络，另 32 个按模板明确留空。对照[原理图](images/c8-schematic.png)与[待布线的 PCB](images/c8-placement.png)。

### 2．用三种入口交叉核对，再换回原封装

```powershell
python -m minboard --chip STM32F103C8T6 --size 25x40 -o outputs/template
python -m minboard --reference examples/r8-uart.json --chip STM32F103C8T6 --size 25x40 -o outputs/migrate
python -m minboard --reference outputs/r8/MinBoard-STM32F103R8T6/MinBoard-STM32F103R8T6.eprj3 --chip STM32F103C8T6 --size 25x40 -o outputs/from-index
python -m minboard --reference outputs/c8/MinBoard-STM32F103C8T6/MinBoard-STM32F103C8T6.eprj3 --chip STM32F103R8T6 --size 30x40 -o outputs/back-to-r8
```

前三项对照案例 1 的 `c8`，最后一项对照 `r8`。逐字节比较索引、`Main.ecfg`、`MCU.esch2`、`Layout.epcb2`。参考来源、报告和检查记录可能不同。使用下列命令可取得哈希值，对照 [replay.json](replay.json) 中 `cases.c8.sha256` 和 `cases.r8.sha256`。

```powershell
Get-ChildItem -Path outputs -Recurse -File -Include *.eprj3,*.ecfg,*.esch2,*.epcb2 | Get-FileHash -Algorithm SHA256 | Format-List
```

### 3．必须保留 PC0

```powershell
python -m minboard --reference examples/r8-require-pc0.json --chip STM32F103C8T6 --size 25x40 -o outputs/pc0
```

期望 `SIGNAL_UNAVAILABLE`。R8 第 8 脚的 PC0 在 C8 上没有引出，C8 同号脚为 VSSA。程序不替用户另选 ADC 通道。可对照[输入文件](../examples/r8-require-pc0.json)。

### 4．板框尺寸无法容纳器件

```powershell
python -m minboard --chip STM32F103C8T6 --size 12x12 -o outputs/small
```

期望 `FIXED_OVERLAP`，冲突对象为电源接口 J1 与主控 U1。此处是摆放检查，制造净距仍需板级规则验证。

### 5．生成并回读三种已布线模板

```powershell
python -m minboard --profile c8-classic --chip STM32F103C8T6 --size 53.34x22.86 --eda lceda-pro -o outputs/c8-classic
python -m minboard --profile c8-mini --chip STM32F103C8T6 --size 52.81x20.78 --eda lceda-pro -o outputs/c8-mini
python -m minboard --profile c8-plus --chip STM32F103C8T6 --size 52.81x20.78 --eda lceda-pro -o outputs/c8-plus
python -m minboard.readback outputs/c8-classic
python -m minboard.readback outputs/c8-mini
python -m minboard.readback outputs/c8-plus
```

| 工程 | 器件 | 编号脚 / 接网脚 | 网络 | 初开飞线 | 初开 PCB DRC 违规 | 重铺后飞线 / 违规 |
|---|---:|---:|---:|---:|---|---|
| R8 预布局 | 15 | 96 / 50 | 9 | 41 | 50 条未连接 | 未重铺 |
| C8 预布局 | 14 | 78 / 46 | 9 | 37 | 46 条未连接 | 未重铺 |
| [C8 Classic R02](c8-classic.md) | 37 | 185 / 182 | 51 | 0 | 0 | 0 / 0 |
| [C8 Mini](c8-mini.md) | 35 | 177 / 175 | 49 | 0 | 0 | 0 / 0 |
| [C8 Plus](c8-plus.md) | 44 | 203 / 201 | 51 | 0 | 0 | 0 / 0 |

**读表时请注意**，接网脚指分配了网络的编号脚，不能据此推断铜线已连通。每组的原理图检查结果均为空，无器件重叠。两种预布局仅接受预期的 `No Connection`，其原生 PCB DRC 状态仍为 `failed`。所有测量都来自未编辑生成物的临时副本。程序核对两端网表、物理盘的网络、层与坐标，中心坐标容差 0.003 mm 用于处理 API 舍入。没有放宽板级 DRC 规则。

单文件格式校验各保留 1 条 `REF_UNVERIFIABLE` 提示，表示跨文档关系无法只靠一个文件证明。另用客户端核对所属板与器件通道。[Classic 专项记录](c8-classic.md)说明了本机离线模式下独立比较接口返回空端点的限制。此处使用两侧各自导出的 JLCEDA 网表与实际物理焊盘复查。

### 6．回归测试

```powershell
python -m unittest discover -v
```

本版共 71 项。单元测试覆盖 [引脚迁移](../tests/test_migrate.py)、[关联和 NC 标记](../tests/test_board_link.py)、[客户端返回值及会话保护](../tests/test_readback.py)等。单元测试可离线运行，其中的模拟数据与上述客户端实跑分别记录。

## 已知边界

仅适配 STM32F103R8T6 与 STM32F103C8T6 的指定单页参考电路。尚不支持任意 PDF、图片识别或任意外围迁移。可调尺寸模式只做预布局，固定板型使用按本版针网与位置核过的布线数据，不能随板框缩放。硬件未打样，尚无上电、USB、晶体、EMC 或其他实物测试结论。基础 CLI 无模型依赖，未计入任何多厂商模型实测。
