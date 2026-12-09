"""命令行入口：simulate / live / registers 三个命令。

    python -m oee.cli simulate --hours 8 --seed 7 --out out
    python -m oee.cli live --seconds 120 --out out
    python -m oee.cli registers

`simulate` 直接在内存里跑仿真；`live` 会真的起一个 Modbus TCP 服务端，
用客户端按周期读寄存器——两种方式算出来的 OEE 应该一致，这也是给协议层留的自测。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .engine import compute_shift, grade
from .line import REG_COUNT, LineConfig, LineSim
from .modbus import DataBank, ModbusClient, ModbusServer
from .report import render_markdown, write_csv, write_json

REGISTER_TABLE = [
    ("+0 / +1", "W1 运行中 / W1 故障"),
    ("+2 / +3", "W2 运行中 / W2 故障"),
    ("+4 / +5", "W3 运行中 / W3 故障"),
    ("+6", "累计产量（件）"),
    ("+7", "累计不良（件）"),
    ("+8", "标准节拍（0.1 s/件）"),
    ("+9", "产线状态 0 生产 / 1 计划停机 / 2 换型 / 3 故障 / 4 待料"),
    ("+10", "当前状态已持续时间（秒）"),
]


def _emit(result, out_dir: str | None, label: str) -> None:
    md = render_markdown(result, title=f"产线 OEE 班次报告 · {label}")
    print(md)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.md").write_text(md, encoding="utf-8")
        write_csv(result, out / "shift.csv")
        write_json(result, out / "oee.json")
        print(f"\n已写出：{(out / 'report.md')}、{(out / 'shift.csv')}、{(out / 'oee.json')}")


def cmd_simulate(args) -> int:
    cfg = LineConfig(seed=args.seed, ideal_cycle_s=args.cycle, mtbf_s=args.mtbf)
    sim = LineSim(cfg).run(args.hours * 3600)
    result = compute_shift(sim.t, sim.total, sim.good, cfg.ideal_cycle_s, sim.losses)
    _emit(result, args.out, f"仿真 {args.hours:g} h · seed {args.seed}")
    return 0


def cmd_live(args) -> int:
    """真起服务端，按周期读寄存器，再算 OEE——验证协议链路和对账逻辑。"""
    cfg = LineConfig(seed=args.seed, ideal_cycle_s=args.cycle, tick_s=args.tick)
    sim = LineSim(cfg)
    bank = DataBank(reg_count=max(REG_COUNT, 32), coil_count=8)
    srv = ModbusServer(bank, port=0).start()
    print(f"[1/3] Modbus TCP 服务端已起：127.0.0.1:{srv.port}")

    start = time.time()
    samples = 0
    try:
        with ModbusClient("127.0.0.1", srv.port) as client:
            print(f"[2/3] 客户端已连，按 {args.tick:.2f}s 周期采样 {args.seconds:.0f}s")
            while sim.t < args.seconds:
                sim.tick()
                bank.write_regs(0, sim.regs)
                bank.write_coils(0, [bool(c) for c in sim.coils])
                regs = client.read_regs(0, 11)
                coils = client.read_coils(0, 3)
                samples += 1
                if sim.state != 0 and regs[9] != sim.state:
                    raise RuntimeError(f"寄存器的产线状态与仿真不一致：{regs[9]} vs {sim.state}")
                if not any(coils):
                    raise RuntimeError("线圈读数异常")
    finally:
        srv.stop()

    print(f"[3/3] 采样 {samples} 次，耗时 {time.time() - start:.1f}s")
    result = compute_shift(sim.t, sim.total, sim.good, cfg.ideal_cycle_s, sim.losses)
    _emit(result, args.out, f"实采 {args.seconds:.0f}s · seed {args.seed}")
    return 0


def cmd_registers(args) -> int:
    print("保持寄存器（FC03，起始 0）")
    print("-" * 52)
    for addr, desc in REGISTER_TABLE:
        print(f"{addr:10} {desc}")
    print("-" * 52)
    print("线圈（FC01）：0/1/2 = 三个工位使能")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="oee", description="产线 OEE 分析：从 Modbus 信号到班次报表")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("simulate", help="内存仿真跑一个班次")
    s.add_argument("--hours", type=float, default=8.0)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--cycle", type=float, default=12.0, help="标准节拍（秒/件）")
    s.add_argument("--mtbf", type=float, default=900.0, help="平均无故障时间（秒）")
    s.add_argument("--out", default="out")
    s.set_defaults(func=cmd_simulate)

    l = sub.add_parser("live", help="起 Modbus 服务端并真实采样")
    l.add_argument("--seconds", type=float, default=120.0)
    l.add_argument("--seed", type=int, default=7)
    l.add_argument("--cycle", type=float, default=12.0)
    l.add_argument("--tick", type=float, default=0.5)
    l.add_argument("--out", default="out-live")
    l.set_defaults(func=cmd_live)

    r = sub.add_parser("registers", help="打印寄存器表")
    r.set_defaults(func=cmd_registers)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
