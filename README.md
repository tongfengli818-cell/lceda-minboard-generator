# 多封装芯片最小系统板生成器

#嘉立创EDA AI生态热身赛

**MinBoard 1.0.0 · 工具生态赛道 · 嘉立创 EDA CLI**

现成的 STM32 核心板放不进外壳，或者想把 64 脚芯片换成 48 脚，该从哪里改？选一个支持的型号，填板框长宽，工具会计算位置、布线、铺地并重开工程。换封装时按信号逐脚核对。R8 第 8 脚是 PC0，C8 同号脚却是 VSSA，涉及这个输入的设计会被拦下。

[观看操作实录与交互样板](https://tongfengli818-cell.github.io/lceda-minboard-generator/) · [下载 v1.0.0](https://github.com/tongfengli818-cell/lceda-minboard-generator/releases/tag/v1.0.0) · [使用手册](docs/guide.md) · [目标验收表](docs/acceptance.md) · [Codex 调用实录与复现](docs/agent-run.md) · [12 组布线对照](docs/benchmark.md)

[![两种已布线板型与演示入口，点击观看工作台实录](docs/demo/poster.png)](https://tongfengli818-cell.github.io/lceda-minboard-generator/)

**补充实测**　[切换网络，对比同一块 R8 的三种排针位置](https://tongfengli818-cell.github.io/lceda-minboard-generator/agent/compare.html)。板框和引脚分配保持不变。换边后 PC0 可以全程走顶层，SWDIO 则需要绕远。页面可以同时看三版的正反面、丝印和地铜。

## 先看四份实际工程

| 想做什么 | 输入 | 可以直接查的结果 |
|---|---|---|
| 调整长宽 | STM32F103C8T6，60 × 27.94 mm | [双面查 PA11](https://tongfengli818-cell.github.io/lceda-minboard-generator/demo/c8/inspection.html) · [引脚速查](https://tongfengli818-cell.github.io/lceda-minboard-generator/demo/c8/index.html) |
| 换成 64 脚板型 | STM32F103R8T6，80 × 35.56 mm | [正背面与丝印](https://tongfengli818-cell.github.io/lceda-minboard-generator/demo/r8/inspection.html) · [原理图](docs/demo/r8/schematic.png) |
| 从 R8 迁移到 C8 | 参考图、目标脚表和外围规则 | [查 SWDIO 从 46 到 34](https://tongfengli818-cell.github.io/lceda-minboard-generator/demo/migration/report.html) · [外围改动](docs/demo/migration/peripheral-review.csv) |
| 改电源口、SWD 和 GPIO | C8，32.75 × 42.22 mm，四针 SWD | [查 SDA 从 PB7 到 J3.4](https://tongfengli818-cell.github.io/lceda-minboard-generator/demo/custom/inspection.html) · [接口配置](examples/c8-interfaces.json) |

## 启动本机工作台

下载源码并完整解压。推荐 Windows、PowerShell 7.2+、Python 3.12 和嘉立创 EDA 专业版，本次客户端为 4.1.148.7025a4ca。启动专业版并确认 `lceda-pro --help` 可用。在源码目录执行以下两条命令，首次安装会在这里新建 `.venv` 并获取依赖。

```powershell
pwsh -NoProfile -File .\Setup-MinBoard.ps1
pwsh -NoProfile -File .\Start-MinBoard.ps1
```

以后双击 `Start-MinBoard.cmd` 即可。在浏览器选择任务、尺寸和接口，点击“生成并检查”。完成后打开联查页，或下载完整工程，解压后在专业版打开其中的 `.eprj3`。保留同目录的 `sch` 与 `pcb` 文件夹。再次启动前请退出本次工作台。环境、CLI 路径、离线安装和可选 Viewer 见 [使用手册](docs/guide.md)。

## 用同一套 CLI 复现

只看迁移、预布局和冲突时，Python 3.10+ 标准库即可，运行 `python examples/acceptance.py --out outputs/quick`。需要布线、原生检查和实铜复核时，完成上面的安装后运行以下任意命令。请为每次生成指定全新目录。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m minboard doctor --json
& $py examples/acceptance.py --out outputs/native --native
& $py -m minboard --profile classic-auto --chip STM32F103C8T6 --size 60x27.94 --progress -o outputs/my-board
& $py -m minboard --chip STM32F103C8T6 --size 32.75x42.22 --config examples/c8-interfaces.json --route --inspect -o outputs/custom
& $py -m unittest discover -s tests -t . -v
```

[可运行案例](examples/acceptance.py)会生成 `results.json`，逐项检查下表。快速模式跑前五例，只验证输入、版图准备和拒绝行为。完整模式再布线、重铺并检查制造文件，包含第六例。

| 案例 | 预期结果 |
|---|---|
| 1. 12 × 12 mm | `FIXED_OVERLAP`，指出电源口 J1 和 U1 的冲突，返回 2，不生成半成品 |
| 2. 要求保留 PC0 | `SIGNAL_UNAVAILABLE`，指出 C8 第 8 脚为 VSSA，返回 2 |
| 3. 生成 R8 参考板 | 得到 30 × 40 mm 原理图和 PCB，保留完整源工程供下一例使用 |
| 4. 从上一例的 `.esch2` 改为 C8 | 核对 48 脚目标表，SWDIO 从 46 脚迁到 34 脚，SWCLK 从 49 迁到 37。移除 C4，示例 C5 改值列为人工复核。源文件保持原样 |
| 5. 定制 C8 接口 | 电源口靠左，SWD 变四针，右侧四路 GPIO 按 TX、RX、SCL、SDA 引出 |
| 6. Classic 改尺寸 | 60 × 27.94 mm，185 个编号焊盘、51 网。初开及重铺后均为 0 飞线、DRC 0 项 |

## 哪些是自动完成的

- **可调 Classic** 按 [板型和机械范围](docs/classic-auto.md) 布置双排针、Type-C、晶体和去耦。按芯片边与排针的真实相对顺序分组，尝试减少转弯和过孔。候选需复核钻后地铜与原生规则。`--search first` 可保留首个合格方案做对照。
- **基础核心板** 可配置外部 3.3 V 针序、下载口和引出的 GPIO，支持本工具的标准单页参考图、目标脚表和有限的阻容改值。CLI 默认只做预布局，`--route --inspect` 执行布线与制造层检查。支持范围、输入字段和迁移命令见 [配置说明](docs/guide.md)。
- **可追查的输出** 包括原生工程、网表、物料和坐标表。打开 `inspection.html` 查正背面、丝印及网络，`verification.json` 查重开和重铺记录，`manufacturing-check.json` 查导出的制造层与钻孔。单文件格式检查与整板 DRC 分开记录。
- **脚本与 Agent** 共用一行 JSON 结果，`--progress` 把进度写到标准错误。开发、调试和案例运行使用了 OpenAI Codex，生成器本身无需模型密钥。未声明其他模型厂商通过实测。

本版本只覆盖 STM32F103C8T6、STM32F103R8T6 的上述电路。超出约束、求解失败或检查未通过时停止生成。软件检查不能代替打样、装配、上电或 USB 信号质量实测。改图后请在专业版重铺并重新检查。

## 更多资料

[画板规则 CLI](docs/board-rules.md) · [固定模板及早期命令](docs/templates.md) · [C8 Classic](docs/c8-classic.md) · [Mini](docs/c8-mini.md) · [Plus](docs/c8-plus.md) · [故障注入](docs/checks.md) · [电路约束](docs/circuit.md)

[ST DS5319](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=28) · [嘉立创 EDA CLI](https://prodocs.lceda.cn/cn/api/guide/cli.html) · [文件夹工程格式](https://github.com/easyeda/easyeda-eprj3-format) · [EasyEDA Viewer](https://github.com/easyeda/easyeda-viewer/tree/v0.7.17)
