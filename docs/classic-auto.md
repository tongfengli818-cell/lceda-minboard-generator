# Classic R02 可调版

从双排针最小系统板起步，给出芯片和外形尺寸，生成可编辑的嘉立创 EDA 专业版工程。生成器按器件组的位置和实际焊盘重算两层线路，在本机专业版重铺地铜，最后用未打开过的副本再次检查。支持这两种器件和同一套 Classic 电路。

| 型号 | 封装 | 默认外形（mm） | 板长范围（mm） | 板高范围（mm） | 两侧排针 | 默认排距 |
|---|---|---|---|---|---|---|
| STM32F103C8T6 | LQFP48 | 53.34 × 22.86 | 53.34～73.66 | 22.86～33.02 | 2 × 20 | 15.24 mm |
| STM32F103R8T6 | LQFP64 | 73.66 × 30.48 | 73.66～93.98 | 30.48～40.64 | 2 × 28 | 22.86 mm |

板长沿排针方向，板高垂直于排针。长宽各自可填三位小数，含上下限。两端接口以板边定位，主控、晶体和去耦居中移动。孔距保持 2.54 mm，排距按板高以 2.54 mm 为步长增加，剩余空间上下均分。例如 C8 从 22.86 增至 25.39 mm 时排距仍为 15.24 mm，到 25.40 mm 时变为 17.78 mm。具体排距见 `verification.json` 的 `static.row_pitch_mm`。板框可调整，插接孔位、排针顺序和机械兼容性仍须对照实物。

## 运行

打开生成好的工程只需要专业版。需要重新生成时，在包含这个版本源码的目录中运行以下命令。已在 Windows、PowerShell 7、Python 3.12 和嘉立创 EDA 专业版 4.1.148.7025a4ca 下使用。需能从命令行调用 `pwsh`（7.2 或更高）和 `lceda-pro`。生成器自带双层寻路器源码，由 PowerShell 在单独进程内编译。几何计算需要 Shapely 2。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-classic.txt
lceda-pro --help
pwsh -NoProfile -File .\New-Classic.ps1 C8 -Out outputs/C8
pwsh -NoProfile -File .\New-Classic.ps1 R8 -Out outputs/R8
pwsh -NoProfile -File .\New-Classic.ps1 C8 60x27.94 -Out outputs/C8-60x27.94
pwsh -NoProfile -File .\New-Classic.ps1 R8 80x35.56 -Out outputs/R8-80x35.56
```

如果已有 Python 和 Shapely，可以用 `-Python` 指定解释器。脚本依次尝试指定解释器、项目的 `.venv`、本机 uv 离线缓存和系统 Python。用 `-Eda` 指定 CLI 程序。每次选择新的输出目录，省略 `-Out` 时脚本在源码目录下建立带时间戳的目录。可选的 `-Viewer` 接受已核对来源的 EasyEDA Viewer `scripts/export.mjs`，用来另外生成原理图和 PCB 图片。

也可以从 Python 直接调用。以下示例生成一个自定长宽的 R8，再从工程文件独立复核。

```powershell
.\.venv\Scripts\python.exe -m minboard --profile classic-auto --chip STM32F103R8T6 --size 78.4x33.2 -o outputs/R8-78.4x33.2
.\.venv\Scripts\python.exe -m minboard.audit outputs/R8-78.4x33.2
.\.venv\Scripts\python.exe -m minboard.readback outputs/R8-78.4x33.2
.\.venv\Scripts\python.exe -m unittest discover -v
```

`classic-auto` 自带布线、重铺和原生检查，不需要另加 `--route`。它使用 Classic R02 的电路、端口分配与封装约定，不接受外部 `--reference`。另有保留的固定模板 `c8-classic`，以及用于自定义参考图迁移的 `core`。后者的 `--route` 可生成基础 UART 核心板，也可按 [配置说明](guide.md) 改接口、尺寸和针序，`--inspect` 增加制造层验证。

## 成组寻优和联查

从 1.0 起，可调 Classic 的默认策略为 `balanced`。程序先生成满足原规则的方案，再从芯片边和两排排针的真实焊盘顺序提取同向信号组。转向反序处会拆组，避免强制交叉。按组协调候选走向后，复核导线、过孔和钻后参考地。任一必要检查未通过的方案不交付。对比方法和保留初解的实例见 [12 组实跑数据](benchmark.md)。

```powershell
pwsh -File .\New-Classic.ps1 C8 60x27.94 -Search first -Out outputs/control
pwsh -File .\New-Classic.ps1 C8 60x27.94 -Search balanced -Out outputs/proposal
```

可选 `thorough` 会让更多候选实际重铺，耗时更长。Python 对应用法为 `--search first`、`--search balanced`、`--search thorough`。在两份 `inspection.html` 中可翻面、开关地铜和丝印、查网络与焊盘。原始读数在 `routing-review.json`。从同一工程导出 Gerber 和钻孔后，对照实铜、端点、焊盘和开窗，记录在 `manufacturing-check.json`。

## 打开和接线

- 完整保留工程子目录，在专业版打开同名 `.eprj3`。原理图在 Main / MCU，PCB 在 Layout。交付的 4 个原生文件相互引用，请勿单独搬走索引文件。
- `index.html` 按正面朝上、USB 在左显示接口。P1 在上、P2 在下，从右端方盘 1 脚向左编号，P3 在右端。用 `pin-map.csv` 查物理脚号与复用限制，`parts.csv` 查装配面和数值，`nets.csv` 查逐网端点。
- C8 的 37 路 GPIO 分为双排针 32 路、SWD 2 路、背面焊点 3 路。R8 的 51 路分别为 46、2、3。P3 提供 PA13、PA14，P4 留 PB2、PD1、PD0 三个可焊接点。P4 不装料。新增的 R8 端子按实际管脚分组，不能套用 C8 针序。
- PC13 驱动指示灯，PB2 参与启动采样，PA11/PA12 与 USB D−/D+ 共用，PA13/PA14 与调试共用，PA15/PB3/PB4 默认关联 JTAG。若要把晶振脚用作 GPIO，需按对应条目处理外接支路与时钟配置。全部有接点的计数不表示能同时作为独立 GPIO 使用。
- BOOT0 和 BOOT1 默认均选 0。板上还有 USB-C、CC 下拉、输入保护、3.3 V 稳压、后备供电、复位键、8 MHz 与 32.768 kHz 晶体、电源指示灯和 PC13 灯。USB 数据连接不代表芯片 ROM 支持 USB 下载。
- 主要引脚依据为 [ST DS5319 引脚图和功能表](https://www.st.com/resource/en/datasheet/stm32f103r8.pdf#page=24) 和 [RM0008 复用配置](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)。C8 原板设计说明保留在 [Classic R02](c8-classic.md)。

## 让脚本核对工程

每次生成同时保存 `design-check.json`。通过 [画板规则 CLI](board-rules.md) 可以查询布局、传入局部几何或重新执行整板检查。离线检查不继承上次原生验收结果。在生成器目录运行

```powershell
pwsh -NoProfile -File .\Get-BoardRules.ps1 check outputs/C8 -Native
```

## 如何判定通过

1. 主控按封装顶视图四边顺序编号。电气针脚间隔 100 mil，框外针长 200 mil。图页四列按 50 mil 网格汇接，排针两格一行，模块之间留两格。PCB 的实体器件和孔距独立计算。
2. 在 0.05 mm 网格上按实际铜边约束寻路。先确定晶振、USB、电源和成组引出，余下线路按走线长度、转角、过孔和冲突代价计算。GND 优先用双面实心铜连接，必要的接地引出和缝合孔避开焊盘。窄板有独立的晶体外壳地孔候选。PD1 从晶体主干上的孔直接换到底面接 P4。寻路后将焊盘、孔环和导线合并检查，尝试消除铜边缺口和叠线，再补地孔。局部调整保护已接分支、USB 主干和去耦回流，保留异网净距并复核合并外缘。有锐角时修整或重新寻路，仍有问题则停止生成。
3. 第一个离线副本由专业版重铺并保存实铜。工具从 POURED 恢复铜区及孔洞，核查全网连通、铜边间距、孔位、二维本体投影及 USB 主干下的底层参考地。保存的 `plan.json` 包含针网、组装坐标、实际寻路结果和地铜轮廓。
4. 对最终工程做静态复算和 CLI 文件检查。单文件可有 `REF_UNVERIFIABLE` 跨文档信息，随后在另一个离线副本确认板归属、器件和通道、两端网表、物理焊盘、层与坐标、原理图检查及 PCB DRC。初开及再次重铺后都要求 0 违规、0 飞线。
5. [规则快照](../minboard/pill/r02_rules.json)来自同一客户端实读的固定 Classic R02。每次核对完整生效配置和开关、逐网分配、网络对与区域规则，重铺前后均须一致。无设置规则的步骤。若客户端版本或配置不同，程序会报告差异并中止，不自动接受新基线。
6. 验收成功后才将临时结果移到目标目录。`verification.json` 内的 `readback.pcb`、`readback.after_repour`、`readback.rules` 分别给出原生初开、重铺后结果及规则证据。可以对未改动的输出重复执行 `minboard.readback`。手工编辑请先另存，在专业版重铺并重新检查。

尺寸范围表示允许求解的窗口。任意输入都要经过本次实际计算和验证。超界、未找到符合原规则的路线、客户端缺失或验证失败均不交付工程。软件检查不涵盖实物安装高度、实际采购件配合、USB 阻抗与波形、晶振起振、稳压温升或上电功能。
