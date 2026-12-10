# oee-lab · 产线 OEE 分析

<p align="center">
<b>从 Modbus 信号到班次 OEE 报表：可用率、性能、良率，以及时间到底去哪了。</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License">
  <img src="https://img.shields.io/badge/version-1.0.0-green.svg" alt="Version">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue.svg" alt="Python">
  <img src="https://img.shields.io/badge/deps-none-success.svg" alt="No dependencies">
  <img src="https://img.shields.io/badge/tests-36%20passed-brightgreen.svg" alt="Tests">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg" alt="Platform">
</p>

## 项目是什么

一个纯标准库实现的产线 OEE（设备综合效率）分析工具：内置三工位产线仿真与 Modbus TCP 服务端，按班次采集信号、计算 A/P/Q、拆解损失，输出 Markdown / CSV / JSON 三份结果。

面向两类使用者：

- **设备 / 自动化工程师** —— 想知道一条线一个班次到底损失在哪、下一刀该改什么。
- **做产线数据看板的开发者** —— 需要一套可校验的口径与寄存器契约，而不是屏幕上一个来源不明的大数字。

## 为什么开发这个项目

市面上的「OEE 看板」大多只展示结果：一个大百分比，加几条曲线。真正难的是三件事：

1. **口径说不清** —— 换型算不算损失？计划停机进不进分母？不同人算出三个数。
2. **数据对不上** —— 产量从 PLC 读、损失从工单填，两边永远差几件，谁也不知道谁错。
3. **结论落不了地** —— 说 OEE 只有 83%，却说不出这 17 个点分别掉在哪。

这个项目把三件事都写进代码：口径集中在 `engine.py`、寄存器地址即契约、报表直接给出「时间去向」与帕累托排序。

## 项目目标

1. **口径写死**：A/P/Q 的分子分母与损失分类只在一处定义，改口径改一行代码
2. **链路可证**：每周期校验「寄存器里的产线状态 == 仿真状态」，协议层写错立刻暴露
3. **结论可读**：报表不止给数字，还给「最大单项损失是哪一类、占多少、先动它」

## ✨ 核心功能

| 功能 | 描述 |
|---|---|
| 产线仿真 | 三工位状态机（运行 / 计划停机 / 换型 / 故障 / 待料），按秒推进并同步到寄存器 |
| Modbus 服务端 | 手写 TCP 服务端 + 客户端，支持 FC01/02/03/04/06/16 与四种异常码 |
| 信号采集 | `live` 模式按周期轮询寄存器，逐周期校验状态一致性 |
| OEE 计算 | A/P/Q 与 OEE、五类损失事件、分档评价（优秀 / 良好 / 一般 / 差） |
| 报表输出 | Markdown 三要素表 + 时间去向 + 帕累托 + 事件流水；CSV 供 Excel；JSON 供看板 |
| 寄存器表导出 | `registers` 子命令打印地址表，PLC 侧照着填即可 |

## 运行效果

一条 8 小时班次（`--hours 8 --seed 7`）的输出：

```
可用率 A  93.2%   运行 23910s ÷ 计划 25650s
性能 P    90.9%   标准节拍 12.0s × 1811 件 ÷ 运行 23910s
良率 Q    98.0%   良品 1774 ÷ 总产 1811
OEE       83.0%（良好）

最大单项损失是「故障」（1280 s，占不可用时间 73.6%）——优先动它。
```

一次 30 分钟实采（`live` 模式，真起 Modbus 服务端）的结果：采样 3600 次、A 92.2% / P 90.4% / Q 98.4%、OEE 82.0%。

完整输出见 [`docs/demo-output.txt`](docs/demo-output.txt)。

## 指标口径

| 指标 | 公式 | 分母怎么来的 |
|---|---|---|
| 可用率 A | 运行时间 ÷ 计划生产时间 | 计划时间 = 班次 − 计划停机 − 换型 |
| 性能 P | 标准节拍 × 总产量 ÷ 运行时间 | 运行时间 = 计划时间 − 故障 − 待料 |
| 良率 Q | 良品数 ÷ 总产量 | —— |
| OEE | A × P × Q | —— |

两个容易踩的口径坑：

1. **换型算不算损失**：默认按「计划内损失」处理，从 `planned_time` 扣除，因此换型不拉低 A。若企业口径不同，改 `engine.compute_shift` 一处即可。
2. **不建模速度损失，P 会恒等于 100%**：仿真中每件都按标准节拍产出时 P 必为 1，OEE 会虚假地好看。因此 `LineConfig.speed_loss` 默认 0.10（实际节拍 = 标准节拍 × 1.10），P 落在 91% 左右——性能损失是现场常态，不建模等于自欺欺人。

## 技术栈

| 技术 | 用途 |
|---|---|
| Python 3.10+（标准库） | 全部实现，无第三方依赖 |
| `struct` | Modbus PDU 与寄存器的二进制编解码 |
| `socketserver` | Modbus TCP 服务端 |
| `csv` / `json` | 报表副产物 |

零第三方依赖的原因：现场机器常常装不了包（离线、无权限、Python 版本杂），因此协议、服务端、报表全部手写，拷过去就能跑；代价是位序与异常码要自己处理，收益是部署成本为零。

## 环境要求

- Python 3.10 及以上
- 无需网络（仿真与本地 Modbus 服务端均在本机回环）
- 终端需能显示中文（报表含中文；`report.md` 可被 GBK 编码）

## 安装与运行

```bash
git clone https://github.com/passlife02/oee-lab.git
cd oee-lab
```

无需安装依赖，直接运行：

```bash
# 1) 跑一个 8 小时班次，出 Markdown 报表 + CSV + JSON
python -m oee.cli simulate --hours 8 --seed 7 --out out

# 2) 起一个真的 Modbus TCP 服务端，按周期采样 30 分钟，再算一遍
python -m oee.cli live --seconds 1800 --seed 7 --out out-live

# 3) 看寄存器表（写 PLC 程序时对着填）
python -m oee.cli registers
```

输出目录：

| 文件 | 用途 |
|---|---|
| `report.md` | 班次报告，可直接贴进周报 |
| `shift.csv` | 时间 / 损失 / 三要素，进 Excel 做图 |
| `oee.json` | 全量结构，给看板或二次开发 |

## 项目结构

```
oee-lab/
├── oee/
│   ├── line.py       产线仿真与状态机（寄存器同步）
│   ├── modbus.py     Modbus TCP 服务端/客户端 + PDU 处理
│   ├── engine.py     OEE 计算与损失分类（口径都在这里）
│   ├── report.py     Markdown / CSV / JSON 输出
│   └── cli.py        simulate / live / registers
├── tests/            36 条用例
├── examples/         30 分钟实采的报告、事件流水与 JSON
├── docs/             demo 输出与实现说明
└── README.md
```

## ⚙️ 配置说明

主要参数集中在 `LineConfig`（`oee/line.py`）：

| 字段 | 默认 | 说明 |
|---|---|---|
| `ideal_cycle_s` | 12.0 | 标准节拍（秒/件） |
| `speed_loss` | 0.10 | 速度损失系数，实际节拍 = 标准节拍 × (1 + speed_loss) |
| `shift_s` | 28800 | 班次时长（8 小时） |
| `planned_stop_s` | 1800 | 计划停机 |
| `changeover_s` | 1350 | 换型 |
| `seed` | 7 | 随机种子，保证可复现 |

寄存器映射（保持寄存器，FC03，起始地址 0）——**地址即契约**，PLC 侧按此填写：

| 地址 | 含义 | 说明 |
|---|---|---|
| +0 / +1 | W1 运行中 / W1 故障 | 0 / 1 |
| +2 / +3 | W2 运行中 / W2 故障 | 0 / 1 |
| +4 / +5 | W3 运行中 / W3 故障 | 0 / 1 |
| +6 | 累计产量 | 件 |
| +7 | 累计不良 | 件 |
| +8 | 标准节拍 | 0.1 s/件（120 = 12.0 s） |
| +9 | 产线状态 | 0 生产 / 1 计划停机 / 2 换型 / 3 故障 / 4 待料 |
| +10 | 当前状态已持续 | 秒 |

线圈（FC01）0 / 1 / 2：三个工位的使能位。

## 运行测试

```bash
python -m unittest discover -s tests -q
# Ran 36 tests in 2.8s
# OK
```

36 条用例分四组：

- `test_line.py`：时间对账（生产时间 + 各损失 = 仿真总时长 ±1s）、产量反推、状态机闸门、可复现
- `test_engine.py`：手算一组数与程序对照、空班次不除零、分档边界
- `test_modbus.py`：PDU 编解码、位序、四种异常码、异常后连接不被打死
- `test_report.py`：报表可被 GBK 编码、四段结构齐全、CSV / JSON 正常写出

## 实现要点（踩过的坑）

1. **状态机第一版是错的**：用递减计数 + 直接改寄存器状态位，故障结束后状态卡在 3，600 秒只出 6 件。改为「显式状态 + `state_until` + 进入记 start / 离开闭合 `LossEvent`」，并加对账用例锁死。
2. **FC01 位序**：线圈按 LSB-first 打包，第 0 位在最低位；测试用 `[1,0,1,1,0,0,0,1,1,0]` 这种不对称序列，写反立刻失败。
3. **异常码不能打死连接**：现场最怕「读错一次整条链路要重连」，用例先制造 0x02 异常，再验证同一连接仍可正常读数。
4. **一个数学减号能干掉整个命令**：口径说明里的 `−`（U+2212）在中 Windows cp936 控制台下让 `print(md)` 抛 `UnicodeEncodeError`，连文件都没写出来。现在有一条 `render_markdown(...).encode("gbk")` 用例把这类字符挡在门外。

## 已知限制

- **仿真 ≠ 真机**：寄存器契约与状态机按现场常见形态设计，但节拍、故障分布仍需按实际产线标定。
- **单班次离线分析**：不做多班次趋势、不做实时流式看板。
- **损失分类固定五类**：计划停机 / 换型 / 故障 / 待料 / 速度损失，更细的归因需要扩展 `LossEvent`。
- **Modbus 仅 TCP**：现场若为 RTU/串口，需另加网关或扩展传输层。

## 路线图

**已完成**

- 三工位产线仿真与寄存器同步
- 手写 Modbus TCP 服务端 / 客户端（FC01/02/03/04/06/16 + 异常码）
- OEE 计算、五类损失、分档评价
- Markdown / CSV / JSON 报表
- 36 条单元测试

**计划中**

- 多班次趋势与周报汇总
- Modbus RTU / 串口网关支持
- 实时看板（可选依赖 Web 框架）

## 贡献指南

欢迎提交 Issue 与 Pull Request：

1. 修改口径类逻辑必须同步补一条手算对照用例
2. 提交前运行 `python -m unittest discover -s tests -q`，确保 36 条全部通过
3. 提交信息使用 `feat:` / `fix:` / `docs:` / `chore:` 前缀

## License

[MIT](LICENSE) © 2026 passlife02

## ⭐ 支持项目

如果这个项目对你有帮助，欢迎 Star、分享或提交改进建议。

- **Issues**：报告 bug、讨论口径差异
- **Discussions**：产线数据采集与 OEE 实践
