# oee-lab

**从 Modbus 信号到班次 OEE 报表：产线的可用率、性能、良率，以及“时间到底去哪了”。**

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-36%20passed-brightgreen)](#测试与踩过的坑)
[![Deps](https://img.shields.io/badge/dependencies-0-lightgrey)](#为什么零第三方依赖)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

很多“OEE 看板”只会在屏幕上挂一个大数字，却说不清这个数是怎么来的。
这个项目反过来做：**先把口径写死，再把信号跑通，最后让报表自己解释每一个百分点掉在哪。**

一条 8 小时的班次，它给出的不是 83% 这个数，而是：

```
可用率 A  93.2%   运行 23910s ÷ 计划 25650s
性能 P    90.9%   标准节拍 12.0s × 1811 件 ÷ 运行 23910s
良率 Q    98.0%   良品 1774 ÷ 总产 1811
OEE       83.0%（良好）

最大单项损失是「故障」（1280 s，占不可用时间 73.6%）——优先动它。
```

---

## 5 分钟跑起来

```bash
git clone https://github.com/passlife02/oee-lab.git
cd oee-lab

# 1) 跑一个 8 小时班次，出 Markdown 报表 + CSV + JSON
python -m oee.cli simulate --hours 8 --seed 7 --out out

# 2) 起一个真的 Modbus TCP 服务端，按周期采样 30 分钟，再算一遍
python -m oee.cli live --seconds 1800 --seed 7 --out out-live

# 3) 看寄存器表（写 PLC 程序时对着填）
python -m oee.cli registers
```

输出（`out/` 目录）：

| 文件 | 用途 |
| --- | --- |
| `report.md` | 班次报告，可直接贴进周报 |
| `shift.csv` | 时间/损失/三要素，进 Excel 做图 |
| `oee.json` | 全量结构，给看板或二次开发 |

`live` 模式会打印采样次数与耗时，并**逐周期校验“寄存器里的产线状态 == 仿真状态”**——
这是协议链路和采集逻辑的自测，跑通即说明 Modbus 这一层没写错。

---

## 口径：这个项目最不愿意含糊的地方

| 指标 | 公式 | 分母怎么来的 |
| --- | --- | --- |
| 可用率 A | 运行时间 ÷ 计划生产时间 | 计划时间 = 班次 − 计划停机 − 换型 |
| 性能 P | 标准节拍 × 总产量 ÷ 运行时间 | 运行时间 = 计划时间 − 故障 − 待料 |
| 良率 Q | 良品数 ÷ 总产量 | —— |
| OEE | A × P × Q | —— |

两个容易踩的口径坑：

1. **换型算不算损失**：本项目的默认口径把换型算“计划内损失”，不进可用率的分母项（`planned_time` 里扣掉），
   所以换型不会拉低 A。如果公司口径把它算损失，改 `engine.compute_shift` 一行即可——
   口径必须写在代码里，而不是散落在某个人的 Excel 里。
2. **不做速度损失，P 会是 100%**：仿真里如果每件都按标准节拍产出，P 恒等于 1，OEE 就虚假地好看。
   所以 `LineConfig.speed_loss` 默认 0.10：实际节拍 = 标准节拍 × 1.10，P 落到 91% 左右。
   **性能损失不是“意外”，它是现场常态**（小停机、操作不熟练、来料波动），不建模就等于自欺欺人。

---

## 架构：四层，每层都能单独测

```
┌──────────────────────────┐
│ line.py     产线仿真      │  三工位状态机 + 寄存器同步（PLC 的程序在这里被模拟）
├──────────────────────────┤
│ modbus.py   协议层        │  FC01/02/03/04/06/16 + 异常码，服务端/客户端都是手写
├──────────────────────────┤
│ engine.py   OEE 计算      │  A/P/Q、损失分类、分档；口径集中在这一层
├──────────────────────────┤
│ report.py   报表          │  Markdown 三要素表 + 时间去向 + 帕累托 + 事件流水
└──────────────────────────┘
        cli.py  simulate / live / registers
```

- **protocol 与业务解耦**：`engine.py` 只吃“班次时长 + 产量 + 损失事件”，不关心数据是仿真来的还是真实采的。
  换真 PLC 只改采集侧，报表和计算一行不动。
- **寄存器即契约**：`line.py` 的 `REGS_*` 与 `README` 的寄存器表一一对应，PLC 侧照着写就是同一套地址。

### 寄存器映射（保持寄存器，FC03，起始 0）

| 地址 | 含义 | 说明 |
| --- | --- | --- |
| +0 / +1 | W1 运行中 / W1 故障 | 0/1 |
| +2 / +3 | W2 运行中 / W2 故障 | 0/1 |
| +4 / +5 | W3 运行中 / W3 故障 | 0/1 |
| +6 | 累计产量 | 件 |
| +7 | 累计不良 | 件 |
| +8 | 标准节拍 | 0.1 s/件（120 = 12.0 s） |
| +9 | 产线状态 | 0 生产 / 1 计划停机 / 2 换型 / 3 故障 / 4 待料 |
| +10 | 当前状态已持续 | 秒 |

线圈（FC01）0/1/2：三个工位的使能位。

---

## 测试与踩过的坑

```bash
python -m unittest discover -s tests -q
# Ran 36 tests in 2.8s
# OK
```

36 条用例分四组：`test_line.py`（时间对账、产量反推、状态机闸门、可复现）、
`test_engine.py`（**手算一组数跟程序对**、空班次不除零、分档边界）、
`test_modbus.py`（PDU 编解码、位序、四种异常码、异常后连接不被打死）、
`test_report.py`（**报表能被 GBK 编码**、四段结构齐全、CSV/JSON 真写出）。

三个真实踩过的坑，都留在代码注释里：

1. **状态机第一版是错的**：用 `_state_left` 递减 + 直接改寄存器状态位，结果故障结束后状态卡在 3，
   600 秒只出了 6 件。重写为“显式状态 + `state_until` + 进入时记 start、离开时闭合 `LossEvent`”，
   并加了一条对账用例：`生产时间 + 各损失 = 仿真总时长（±1 s）`。这条用例现在一挂，OEE 一定算错。
2. **FC01 位序**：线圈按 LSB-first 打包，第 0 位在最低位。测试里专门用
   `[1,0,1,1,0,0,0,1,1,0]` 这种不对称序列，写反了立刻红。
3. **异常码不能打死连接**：现场最烦“读错一次整条链路要重连”。用例 `test_server_keeps_responding_after_exception`
   先制造 0x02 异常，再验证同一个连接还能正常读数。
4. **一个数学减号能把整个命令干掉**：口径说明原来写的是 `−`（U+2212），在中文 Windows 的 cp936 控制台下
   `python -m oee.cli simulate` 直接 `UnicodeEncodeError` 崩在 `print(md)`，连文件都没写出来——
   代码算得再对，屏幕上出不来等于零。现在 `test_report.py` 里有一条 `render_markdown(...).encode("gbk")`，
   把这类字符永久挡在门外。**中文环境要单独测一遍**，别只测“逻辑对不对”。

## 为什么零第三方依赖

现场机器常常装不了包（离线、没权限、Python 版本乱）。所以 Modbus 编解码、TCP 服务端、
报表渲染全部用标准库手写：`struct` / `socketserver` / `csv` / `json`。
代价是要自己处理位序和异常码，收益是**拷过去就能跑**。

## 目录

```
oee/
  line.py       产线仿真与状态机（寄存器同步）
  modbus.py     Modbus TCP 服务端/客户端 + PDU 处理
  engine.py     OEE 计算与损失分类（口径都在这里）
  report.py     Markdown / CSV / JSON 输出
  cli.py        simulate / live / registers
tests/          36 条用例
examples/       一次 30 分钟实采的报告、事件流水与 JSON
docs/           demo 输出与实现说明
```

## License

MIT，见 [LICENSE](LICENSE)。
