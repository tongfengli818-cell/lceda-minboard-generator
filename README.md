# 多封装芯片最小系统板生成器

#嘉立创EDA AI生态热身赛

工具生态赛道 · 嘉立创 EDA CLI

同一款 MCU 从 64 脚换成 48 脚，原来第 8 脚接的模拟输入还能接在第 8 脚吗？

以 STM32F103R8T6 换 STM32F103C8T6 为例，前者的 8 脚是 PC0，后者的 8 脚是 VSSA。照搬脚号会把信号接到模拟地。这个工具从功能和电气连接出发，逐脚核对目标封装，遇到不能保留的连接就指出原因。

[可调 Classic 双排针板](docs/classic-auto.md) · [画板规则 CLI](docs/board-rules.md) · [目标验收表与实跑步骤](docs/acceptance.md) · [原始命令与返回值](docs/replay.json) · [故障注入验证](docs/checks.md) · [C8 经典版正反面](docs/c8-classic.md)

| 想做什么 | 选择 | 能拿到什么 |
|---|---|---|
| **按 Classic R02 做可调尺寸的 C8 / R8** | `classic-auto` 或 `New-Classic.ps1` | 双排针、Type-C、双跳帽、双晶体、全 IO 接点。按尺寸计算布局布线、重铺双面地铜并在专业版回读 |
| **让脚本或模型直接检查铜形和回流** | `python -m minboard rules list` 或 `Get-BoardRules.ps1` | 查询预接、回流带和输入格式，按违规坐标试算入盘修整，取回 JSON 补丁并复验 |
| 调整尺寸、在 R8 与 C8 之间换封装 | `core`，默认 | 可编辑的原理图、PCB 预布局、逐脚迁移表、冲突说明。布线需另做 |
| 默认尺寸核心板自动布线 | `core --route` | C8 25 × 40 mm 或 R8 30 × 40 mm，双面 GND 实铜、自动走线及原生回读记录 |
| 直接打开双排针 C8 板 | `c8-classic`、`c8-mini`、`c8-plus` | 固定尺寸的原理图、双层走线与地铜、37 路 GPIO 引出表。改板后需重新检查 |

## 可调 Classic · C8 与 R8

在已安装嘉立创 EDA 专业版、`lceda-pro` 和 PowerShell 7.2+ 的 Windows 电脑上，进入含 `New-Classic.ps1` 的源码根目录。按[运行说明](docs/classic-auto.md)准备 Python 3.12 和 Shapely 2。只看已生成的工程时，可直接用专业版打开文件夹内的 `.eprj3`。

```powershell
pwsh -File .\New-Classic.ps1 C8
pwsh -File .\New-Classic.ps1 R8
pwsh -File .\New-Classic.ps1 C8 60x27.94 -Out outputs/C8-wide
pwsh -File .\New-Classic.ps1 R8 80x35.56 -Out outputs/R8-wide
```

C8 默认 53.34 × 22.86 mm，37 路 GPIO 可接触。R8 默认 73.66 × 30.48 mm，51 路 GPIO 可接触。两排各 20 针或 28 针，PA13/PA14 走 SWD，PB2/PD1/PD0 另留背面焊点。部分引脚复用晶振、USB、调试和启动电平，使用前查看各自的 `index.html`。

每次生成都要在离线临时副本核对 Classic R02 的生效规则，验证双端网表和物理焊盘。交付工程重开及再次重铺后均须零飞线、DRC 零项。失败不输出半成品。[支持范围和复查步骤](docs/classic-auto.md)

## 固定尺寸模板和基础用法

![C8 Classic R02 原生 PCB，由 EasyEDA Viewer 读取本工具生成的工程导出](docs/images/c8-classic-pcb.png)

*上图是 C8 Classic R02 的已布线模板。双层板 53.34 × 22.86 mm，使用 Type-C、双跳帽与两颗贴片晶体。尚未打样。*

### 运行固定 C8 模板

需要 Python 3.10 或更高版本。下载本仓库的 ZIP 并解压，或用 Git 取得源代码。以下命令可在 Windows PowerShell 运行，若本机命令是 `py -3`，将 `python` 相应替换。

```powershell
git clone https://github.com/tongfengli818-cell/lceda-minboard-generator.git
cd lceda-minboard-generator
python -m minboard --profile c8-classic --chip STM32F103C8T6 --size 53.34x22.86 -o outputs/first
python -m minboard.audit outputs/first
```

打开 `outputs/first/index.html` 查接口和复用条件。用嘉立创 EDA 专业版打开子目录内的 `.eprj3` 即可编辑。静态核对会返回 `ok: true`，37 个器件，185 个编号脚，51 个网络。需要验证实际连通时，按下文运行 `minboard.readback`。

## 默认尺寸核心板自动布线

在已启动嘉立创 EDA 专业版、`lceda-pro --help` 可用的环境中运行。可通过 `--eda` 指定 CLI 路径。每次使用新输出目录。

```powershell
python -m minboard --route --chip STM32F103C8T6 --size 25x40 -o outputs/core-c8
python -m minboard --route --chip STM32F103R8T6 --size 30x40 -o outputs/core-r8
python -m minboard.readback outputs/core-c8
python -m minboard.readback outputs/core-r8
```

只支持默认 3.3 V、HSI、SWD、PA9/PA10 UART 电路及上述两组尺寸。接受迁移后针网和接口顺序与默认值完全相同的参考输入。其他配置请省略 `--route` 生成预布局。

程序按实际焊盘计算去耦和分支路径。长线走顶层，UART 用两组过孔短距离从底层越过上侧引脚。地焊盘采用直接连接，密脚 VSS/VSSA 另有就近接地短线。首个无头离线副本用于生成双面实铜，只取回铺铜轮廓。程序再用独立副本重开成品并重铺，核对网表、焊盘、飞线和 DRC。两次检查均须零飞线、零违规，失败时不发布输出目录。

成功时返回 `routed_core`，结果见 `verification.json` 的 `readback`。保留整个文件夹工程，打开其中的 `.eprj3`。只做软件验证，改图后需重新检查。原有[验收记录](docs/acceptance.md)对应不带 `--route` 的旧版流程。

## 四个测试案例

在仓库根目录运行。基础命令只用标准库，无需账号、模型密钥或联网。每次选一个不存在的输出目录，工具不会覆盖旧结果。

```shell
python -m minboard --chip STM32F103C8T6 --size 25x40 -o outputs/template
python -m minboard --reference examples/r8-uart.json --chip STM32F103C8T6 --size 25x40 -o outputs/migrate
python -m minboard --reference examples/r8-require-pc0.json --chip STM32F103C8T6 --size 25x40 -o outputs/pc0
python -m minboard --chip STM32F103C8T6 --size 12x12 -o outputs/small
python -m unittest discover -v
```

| 案例 | 预期结果 |
|---|---|
| 直接起板 | 25 × 40 mm，14 个器件、9 个网络，46 个分配了网络的引脚 |
| R8 → C8 | SWDIO 从 46 到 34，SWCLK 从 49 到 37。去掉 VDD_4 / VSS_4 和相应的 C4，保留 VDD_3 的 C5 |
| 必须保留 PC0 | 返回码 2，`SIGNAL_UNAVAILABLE`，指出目标 8 脚为 VSSA |
| 板框过小 | 返回码 2，`FIXED_OVERLAP`，指出 J1 与 U1 的间隔不足 |

**后两条命令有意触发拒绝，不会创建结果目录。** 正常生成返回码 0。参考 JSON 无法读取或内容冲突返回 2，输出文件系统出错返回 3。程序向标准输出写入一行 UTF-8 JSON。参数语法错误由命令行解析器提示。

## 直接读取 R8 原理图

第一步用 R8 模板生成 30 × 40 mm 参考工程。第二步直接读取原理图图页，改成 C8 和 25 × 40 mm 板框。第三步从新工程文件逐脚复核。

```shell
python -m minboard --chip STM32F103R8T6 --size 30x40 -o outputs/r8
python -m minboard --reference outputs/r8/MinBoard-STM32F103R8T6/sch/Main/MCU.esch2 --chip STM32F103C8T6 --size 25x40 -o outputs/c8
python -m minboard.audit outputs/c8
```

第二步也可直接指定 `outputs/r8/MinBoard-STM32F103R8T6/MinBoard-STM32F103R8T6.eprj3`。程序从索引定位原理图，并在有 `Main.ecfg` 时核对所属板。它不读取参考 PCB 或旁边的计划文件。单独复制原始 `.esch2` 也可运行。若需校验格式，在对应的生成命令上增加 `--eda lceda-pro`。

**适用范围**仅为本工具定义的单页参考电路，含指定的内嵌封装、符号、位号与接线。工具从图页恢复 U1 的引脚连接和 J3 信号顺序，核对其余器件。额外元件、不同电容值、多页工程或不支持的连接方式均应先人工处理。尚不支持任意客户工程、PDF 或引脚截图。



这个例子保留供电、SWD 和串口引出，并为 3 对数字电源重新安排去耦。用 `outputs/c8/report.html` 可查每个引脚的去向。

![从 R8 参考图生成的 C8 原理图，来自本次工程的 EasyEDA Viewer 导出](docs/images/c8-schematic.png)

[查看 PCB 预布局原图](docs/images/c8-placement.png) · [阅读早期验证记录](docs/first-check.md) · [查看错接和断线反例](docs/checks.md)

## 嘉立创 EDA CLI 格式校验

安装并启动嘉立创 EDA 专业版桌面客户端。以下命令假设 `lceda-pro` 已加入 PATH，也可以将它换成加引号的可执行文件完整路径。已在 Windows 上用 4.1.140.8cc86230 测试。

```shell
python -m minboard --reference examples/r8-uart.json --chip STM32F103C8T6 --size 25x40 --eda lceda-pro -o outputs/checked
```

指定 `--eda` 后，工具对新文件分别执行 `lceda-pro format validate --file`，检查进程状态、两级成功标志、错误数量和问题列表。任一文件校验失败时保留错误信息，取消生成。全程不打开编辑窗口。未传入时写出同样的工程，记录未执行 CLI 检查。

### 让嘉立创专业版独立重开并逐脚核对

在装有专业版且 `lceda-pro` 可调用的电脑上，先生成上面的 `first` 与 `c8`。也可以在下列命令后追加 `--eda "完整的可执行文件路径"`。

```powershell
python -m minboard.readback outputs/first
python -m minboard.readback outputs/c8
```

`readback` 只读取当前版本未经编辑的输出。它在临时目录中重新核对工程文件，使用 CLI 新建独立的无界面离线会话，检查图页和 PCB 的归属、器件通道、两边的实际网表、装配属性、物理焊盘所在层和坐标。已布线模板在副本中重铺后再检查一次。检查结束释放自己的会话，不保存改动，不接管其他窗口。

| 样例 | `stage` | 首次打开 | 重铺后 |
|---|---|---|---|
| `first` 经典版 | `routed_template` | 185 个编号脚，0 飞线、0 项 PCB DRC 违规 | 0 飞线、0 项违规 |
| `c8` 迁移板 | `placement` | 78 个编号脚，37 条飞线，46 条 `No Connection` | 未布线，不重铺 |

**读数要结合阶段看。** 返回 `ok: true` 表示实读结果符合该阶段的预期。迁移板的 `pcb.drc` 仍为 `failed`。检查结果写到标准输出，不回填生成时的 `verification.json`。当前已验证的客户端版本与五组读数见[目标验收表](docs/acceptance.md)。

## 已布线样例 · C8 Classic、Mini 与 Plus

三种板型均为 STM32F103C8T6 双层板，37 个 GPIO 都有物理接点。Classic 采用 53.34 × 22.86 mm 的经典双排针布局，Mini 与 Plus 采用 52.81 × 20.78 mm 的另一套接口位置。每次生成时请指定新目录。

### C8 Classic Type-C 经典版 R02

两组 BOOT 跳帽、一个复位键、PC13 低有效灯、两个贴片晶体和 Type-C。两排方焊盘在 SWD 端，靠 USB 的上排头两孔均为 GND。[查看正反面、原理图、PCB 和验证记录](docs/c8-classic.md)

```powershell
python -m minboard --profile c8-classic --chip STM32F103C8T6 --size 53.34x22.86 -o outputs/c8-classic
python -m minboard.audit outputs/c8-classic
```

在专业版打开 `outputs/c8-classic/C8-Classic-TypeC-R02-STM32F103C8T6/C8-Classic-TypeC-R02-STM32F103C8T6.eprj3`。请保留整个工程文件夹，包括 `sch/Main/Main.ecfg`。用 `outputs/c8-classic/index.html` 查看针序和复用条件。R02 采用四列原理图和新版走线。旧 R01 工程可继续用 `minboard.audit` 校验，请为新版指定新目录。

### C8 Mini 精简版

保留 Type-C、供电及防倒灌、双晶振、复位、启动、电源灯、SWD 和 IO 引出。[查看 Mini 原理图、PCB 和复核记录](docs/c8-mini.md)

```powershell
python -m minboard --profile c8-mini --chip STM32F103C8T6 --size 52.81x20.78 -o outputs/c8-mini
python -m minboard.audit outputs/c8-mini
```

专业版打开 `outputs/c8-mini/C8-Mini-STM32F103C8T6/C8-Mini-STM32F103C8T6.eprj3`，请保留整个工程文件夹，包括 `sch/Main/Main.ecfg`。打开 `outputs/c8-mini/index.html` 查看引脚复用表。

### C8 Plus 扩展版

需要用户键、蓝灯、焊桥和选装 SPI Flash 焊盘时可使用 Plus。

```powershell
python -m minboard --profile c8-plus --chip STM32F103C8T6 --size 52.81x20.78 -o outputs/c8-plus
python -m minboard.audit outputs/c8-plus
```

在专业版打开 `outputs/c8-plus/C8-Plus-STM32F103C8T6/C8-Plus-STM32F103C8T6.eprj3`。保留整个工程文件夹。在浏览器打开同级输出的 `index.html` 可按接口查找芯片脚号、复用和默认装配状态。

固定模板基于市售双排针核心板的接口独立设计，含原理图、双面布线和实铜。两排针引出 32 路 IO，SWD 占 2 路，背面另补 3 路焊点。需要改尺寸并保留 Classic 功能时使用 `classic-auto`，迁移自定义参考电路时使用 `core`。各固定板型分别保存了对应的布线与地铜，不能缩放套用。[查看实图、设计依据和专业版检查](docs/c8-plus.md)

## 核对默认模式的输出

- **先打开 `report.html`**。按管脚、脚号或网络筛选迁移表，再查网络端点和器件位置。报告无需联网，原始数据链接指向同目录文件。
- 保留整个 `MinBoard-型号/` 文件夹，入口在其中同名的 `.eprj3`。`sch/Main/Main.ecfg` 记录原理图所属板，`sch/Main/MCU.esch2` 和 `pcb/Layout.epcb2` 分别包含原理图和 PCB，单独复制索引会丢失设计。
- `verification.json` 记录真实执行的检查和提示。格式检查不能证明已通过编辑器重开、原生网表或 DRC 验收。
- 工具在发布结果之前，从落盘文件检查图页、板子、嵌入符号、封装、物理焊盘和目标网络。可以在原始生成目录中运行 `python -m minboard.audit outputs/migrate` 重新核对。它仅理解本工具的文件结构，编辑器重新保存后的任意工程不在适用范围内。
- `plan.json` 包含目标逐脚连接、板框、封装、焊盘绝对坐标和针网分组。坐标单位为 mm，顶视图左下角为原点，Y 向上。
- `pin-map.csv`、`parts.csv`、`nets.csv` 分别可查脚号迁移、器件位置和各网络全部端点。
- `reference.json` 是本次使用的参考输入。可以编辑副本并用 `--reference` 重新生成。

默认 core 模式输出电路连接方案和 PCB 预布局，尚未布线。矩形包络检查仅用于粗筛碰撞，不能用于投板。请先看[参考电路与适用条件](docs/circuit.md)，再按[目标验收表](docs/acceptance.md)复核。可查看[故障注入案例](docs/checks.md)了解两类检查各自的作用。

### 可选的原图预览

默认报告只含核对数据。若希望把工程实图一同嵌入报告，可按[官方 EasyEDA Viewer](https://github.com/easyeda/easyeda-viewer/tree/v0.7.17)说明准备本地 `scripts/export.mjs`、`dist/index.html`、Node.js、puppeteer-core 和 Chrome 或 Edge。把 `--viewer-export ../easyeda-viewer/scripts/export.mjs` 加到生成命令里。脚本会在本机执行，请仅指向已核对来源的版本。

该选项让只读查看器打开本次工程副本，并把原理图、PCB 两张原始 PNG 写入核对单。若导出失败会报错，不会生成替代图。此步不代替专业版客户端重开或电气验收。

参考 [ST STM32F103x8/xB 数据手册 DS5319，表 5](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=28)。

工程格式依据 [嘉立创 EDA 命令行文档](https://prodocs.lceda.cn/cn/api/guide/cli.html)和[官方文件夹工程规范](https://github.com/easyeda/easyeda-eprj3-format)。符号和封装由程序按本模板绘制，排针及阻容为通用几何假设，未绑定具体采购料号。
