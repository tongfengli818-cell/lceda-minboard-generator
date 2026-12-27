# 多封装芯片最小系统板生成器

#嘉立创EDA AI生态热身赛

工具生态赛道 · 嘉立创 EDA CLI

同一款 MCU 从 64 脚换成 48 脚，原来第 8 脚接的模拟输入还能接在第 8 脚吗？

以 STM32F103R8T6 换 STM32F103C8T6 为例，前者的 8 脚是 PC0，后者的 8 脚是 VSSA。照搬脚号会把信号接到模拟地。这个工具从功能和电气连接出发，逐脚核对目标封装，遇到不能保留的连接就指出原因。

## 已布线样例 · C8 Classic、Mini 与 Plus

三种板型均为 STM32F103C8T6 双层板，37 个 GPIO 都有物理接点。Classic 采用 53.34 × 22.86 mm 的经典双排针布局，Mini 与 Plus 采用 52.81 × 20.78 mm 的另一套接口位置。用 Python 3.10 或更高版本在仓库根目录生成到新目录。

### C8 Classic Type-C 经典版 R02

两组 BOOT 跳帽、一个复位键、PC13 低有效灯、两个贴片晶体和 Type-C。两排方焊盘在 SWD 端，靠 USB 的上排头两孔均为 GND。[查看正反面、原理图、PCB 和验证记录](docs/c8-classic.md)

```powershell
python -m minboard --profile c8-classic --chip STM32F103C8T6 --size 53.34x22.86 -o outputs/c8-classic
python -m minboard.audit outputs/c8-classic
```

在专业版打开 `outputs/c8-classic/C8-Classic-TypeC-R02-STM32F103C8T6/C8-Classic-TypeC-R02-STM32F103C8T6.eprj3`。保留同目录下的 sch 和 pcb。用 `outputs/c8-classic/index.html` 查看针序和复用条件。R02 采用四列原理图和新版走线。旧 R01 工程可继续用 `minboard.audit` 校验，请为新版指定新目录。

### C8 Mini 精简版

保留 Type-C、供电及防倒灌、双晶振、复位、启动、电源灯、SWD 和 IO 引出。[查看 Mini 原理图、PCB 和复核记录](docs/c8-mini.md)

```powershell
python -m minboard --profile c8-mini --chip STM32F103C8T6 --size 52.81x20.78 -o outputs/c8-mini
python -m minboard.audit outputs/c8-mini
```

专业版打开 `outputs/c8-mini/C8-Mini-STM32F103C8T6/C8-Mini-STM32F103C8T6.eprj3`，保留同目录下的 sch 和 pcb。打开 `outputs/c8-mini/index.html` 查看引脚复用表。

### C8 Plus 扩展版

需要用户键、蓝灯、焊桥和选装 SPI Flash 焊盘时可使用 Plus。

```powershell
python -m minboard --profile c8-plus --chip STM32F103C8T6 --size 52.81x20.78 -o outputs/c8-plus
python -m minboard.audit outputs/c8-plus
```

在专业版打开 `outputs/c8-plus/C8-Plus-STM32F103C8T6/C8-Plus-STM32F103C8T6.eprj3`。保留整个工程文件夹。在浏览器打开同级输出的 `index.html` 可按接口查找芯片脚号、复用和默认装配状态。

固定模板基于市售双排针核心板的接口独立设计，含原理图、双面布线和实铜。两排针引出 32 路 IO，SWD 占 2 路，背面另补 3 路焊点。改尺寸、换封装或迁移参考图时，使用下面的 `core` 流程。各固定板型分别保存了对应的布线与地铜，不能缩放套用。[查看实图、设计依据和专业版检查](docs/c8-plus.md)

## 首个可复现样例

从一张 30 × 40 mm R8 参考板的原理图生成 25 × 40 mm C8 工程。保留供电、SWD 和串口引出，重新安排 3 对数字电源的去耦。生成结果含原理图、未布线的 PCB 预布局、逐脚对照和检查记录。

![从 R8 参考图生成的 C8 原理图，来自本次工程的 EasyEDA Viewer 导出](docs/images/c8-schematic.png)

[查看 PCB 预布局原图](docs/images/c8-placement.png) · [阅读首轮实测记录](docs/first-check.md) · [查看错接和断线反例](docs/checks.md)

## 两种用法

- **按模板起板**。指定受支持的芯片型号、板框尺寸和接口，生成一块便于修改的最小系统板。
- **从参考设计换封装**。保留已核对的接口和外围连接，逐项说明引脚变化、缺少的功能及需要重新核实的条件。

## 快速运行

使用 Python 3.10 或更高版本，在仓库根目录打开终端。基础命令只用标准库，无需账号、模型密钥或联网。每次选一个不存在的输出目录，工具不会覆盖旧结果。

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

### 使用嘉立创 EDA CLI

安装并启动嘉立创 EDA 专业版桌面客户端。以下命令假设 `lceda-pro` 已加入 PATH，也可以将它换成加引号的可执行文件完整路径。已在 Windows 上用 4.1.140.8cc86230 测试。

```shell
python -m minboard --reference examples/r8-uart.json --chip STM32F103C8T6 --size 25x40 --eda lceda-pro -o outputs/checked
```

指定 `--eda` 后，工具对新文件分别执行 `lceda-pro format validate --file`，检查进程状态、两级成功标志、错误数量和问题列表。任一文件校验失败时保留错误信息，取消生成。全程不打开编辑窗口。未传入时写出同样的工程，记录未执行 CLI 检查。

### 从 R8 原理图生成 C8

第一步用 R8 模板生成 30 × 40 mm 参考工程。第二步直接读取原理图图页，改成 C8 和 25 × 40 mm 板框。第三步从新工程文件逐脚复核。

```shell
python -m minboard --chip STM32F103R8T6 --size 30x40 -o outputs/r8
python -m minboard --reference outputs/r8/MinBoard-STM32F103R8T6/sch/Main/MCU.esch2 --chip STM32F103C8T6 --size 25x40 -o outputs/c8
python -m minboard.audit outputs/c8
```

第二步也可直接指定 `outputs/r8/MinBoard-STM32F103R8T6/MinBoard-STM32F103R8T6.eprj3`。程序只从索引定位原理图，不读取参考 PCB 或旁边的计划文件。单独复制原始 `.esch2` 也可运行。若需校验格式，在对应的生成命令上增加 `--eda lceda-pro`。

**适用范围**仅为本工具定义的单页参考电路，含指定的内嵌封装、符号、位号与接线。工具从图页恢复 U1 的引脚连接和 J3 信号顺序，核对其余器件。额外元件、不同电容值、多页工程或不支持的连接方式均应先人工处理。尚不支持任意客户工程、PDF 或引脚截图。

### 核对输出

- **先打开 `report.html`**。按管脚、脚号或网络筛选迁移表，再查网络端点和器件位置。报告无需联网，原始数据链接指向同目录文件。
- 保留整个 `MinBoard-型号/` 文件夹，入口在其中同名的 `.eprj3`。同级 `sch/Main/MCU.esch2` 和 `pcb/Layout.epcb2` 分别包含原理图和 PCB，单独复制索引会丢失设计。
- `verification.json` 记录真实执行的检查和提示。格式检查不能证明已通过编辑器重开、原生网表或 DRC 验收。
- 工具在发布结果之前，从落盘文件检查图页、板子、嵌入符号、封装、物理焊盘和目标网络。可以在原始生成目录中运行 `python -m minboard.audit outputs/migrate` 重新核对。它仅理解本工具的文件结构，编辑器重新保存后的任意工程不在适用范围内。

- `plan.json` 包含目标逐脚连接、板框、封装、焊盘绝对坐标和针网分组。坐标单位为 mm，顶视图左下角为原点，Y 向上。
- `pin-map.csv`、`parts.csv`、`nets.csv` 分别可查脚号迁移、器件位置和各网络全部端点。
- `reference.json` 是本次使用的参考输入。可以编辑副本并用 `--reference` 重新生成。

默认 core 模式输出电路连接方案和 PCB 预布局，尚未布线。矩形包络检查仅用于粗筛碰撞，不能用于投板。请先看[参考电路与适用条件](docs/circuit.md)，再按[验收计划](docs/acceptance.md)复核。可查看[故障注入案例](docs/checks.md)了解两类检查各自的作用。

### 可选的原图预览

默认报告只含核对数据。若希望把工程实图一同嵌入报告，可按[官方 EasyEDA Viewer](https://github.com/easyeda/easyeda-viewer/tree/v0.7.17)说明准备本地 `scripts/export.mjs`、`dist/index.html`、Node.js、puppeteer-core 和 Chrome 或 Edge。把 `--viewer-export ../easyeda-viewer/scripts/export.mjs` 加到生成命令里。脚本会在本机执行，请仅指向已核对来源的版本。

该选项让只读查看器打开本次工程副本，并把原理图、PCB 两张原始 PNG 写入核对单。若导出失败会报错，不会生成替代图。此步不代替专业版客户端重开或电气验收。

参考 [ST STM32F103x8/xB 数据手册 DS5319，表 5](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=28)。

工程格式依据 [嘉立创 EDA 命令行文档](https://prodocs.lceda.cn/cn/api/guide/cli.html)和[官方文件夹工程规范](https://github.com/easyeda/easyeda-eprj3-format)。符号和封装由程序按本模板绘制，排针及阻容为通用几何假设，未绑定具体采购料号。
