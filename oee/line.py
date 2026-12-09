"""产线仿真：一条 3 工位产线，按固定节拍推进，并把时间损失带时间戳记下来。

视角说明（和 gateway 那个仓库不同）：那边关心"采到多少点、怎么传上去"，
这里关心"这一班到底有多少时间在产出、损失在哪儿"——OEE 的可用率必须由
带时间戳的损失事件算出来，不能靠事后看某个瞬间的状态位。

寄存器映射（保持寄存器，FC03 读）：

    +0  W1 运行中        +1  W1 故障
    +2  W2 运行中        +3  W2 故障
    +4  W3 运行中        +5  W3 故障
    +6  累计产量（件）
    +7  累计不良（件）
    +8  理想节拍（0.1 秒/件，120 = 12.0 s/件）
    +9  产线状态（0 生产 / 1 计划停机 / 2 换型 / 3 故障 / 4 待料）
    +10 当前状态已持续的时间（秒）

线圈（FC01 读）：0/1/2 = 三个工位使能。

仿真时间与真实时间解耦：`run(600)` 一次算完 600 秒，不需要真的等 10 分钟。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

# ---------------------------------------------------------------- 寄存器地址

W1_RUN, W1_FAULT = 0, 1
W2_RUN, W2_FAULT = 2, 3
W3_RUN, W3_FAULT = 4, 5
TOTAL_COUNT, REJECT_COUNT = 6, 7
IDEAL_CYCLE = 8
LINE_STATE = 9
STATE_AGE = 10

REG_COUNT = 16

STATE_PRODUCING = 0
STATE_PLANNED_STOP = 1
STATE_CHANGEOVER = 2
STATE_FAULT = 3
STATE_STARVE = 4

STATE_NAMES = {
    STATE_PRODUCING: "生产",
    STATE_PLANNED_STOP: "计划停机",
    STATE_CHANGEOVER: "换型",
    STATE_FAULT: "故障",
    STATE_STARVE: "待料",
}

# 六大损失里，planned / changeover 属于"计划内"，其余是不可用时间
LOSS_KIND_BY_STATE = {
    STATE_PLANNED_STOP: "planned",
    STATE_CHANGEOVER: "changeover",
    STATE_FAULT: "fault",
    STATE_STARVE: "starve",
}


@dataclass
class LossEvent:
    """一段连续的时间损失。"""

    start: float
    duration: float
    kind: str          # planned / changeover / fault / starve
    station: int = 0   # 1..3，产线级记 0
    reason: str = ""

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def planned(self) -> bool:
        return self.kind in ("planned", "changeover")


@dataclass
class LineConfig:
    stations: int = 3
    ideal_cycle_s: float = 12.0        # 理想节拍：一件 12 秒
    tick_s: float = 0.5                # 仿真步长
    seed: int = 7
    # 事件周期（秒）；mtbf 用指数分布，模拟"平均多久坏一次"
    planned_stop_every_s: float = 1800.0
    planned_stop_s: float = 120.0
    changeover_every_s: float = 1800.0
    changeover_s: float = 90.0
    starve_every_s: float = 1200.0
    starve_s: float = 20.0
    mtbf_s: float = 900.0
    mttr_s: float = 40.0
    reject_rate: float = 0.02           # 不良率
    speed_loss: float = 0.10            # 速度损失：实际节拍比标准慢 10%（OEE 的 P < 100%）


class LineSim:
    """产线仿真。`tick()` 推进一个步长；`run(seconds)` 一次跑完。"""

    def __init__(self, cfg: LineConfig | None = None) -> None:
        self.cfg = cfg or LineConfig()
        self.rng = random.Random(self.cfg.seed)
        self.t = 0.0
        self.state = STATE_PRODUCING
        self.state_start = 0.0
        self.losses: list[LossEvent] = []
        self.total = 0
        self.reject = 0
        self.regs = [0] * REG_COUNT
        self.coils = [1] * self.cfg.stations
        self.regs[IDEAL_CYCLE] = int(round(self.cfg.ideal_cycle_s * 10))
        self._cycle_accum = 0.0
        self._pending: tuple[str, int, str] | None = None
        self._faulted_station = 0
        # 事件调度：下一次触发的时间点
        self._next_planned = self.cfg.planned_stop_every_s
        self._next_changeover = self.cfg.changeover_every_s
        self._next_starve = self.cfg.starve_every_s
        self._next_fault = self.t + self.rng.expovariate(1.0 / self.cfg.mtbf_s)

    # ------------------------------------------------------------ 状态切换

    def _enter(self, state: int, duration: float, reason: str, station: int = 0) -> None:
        self._close_current()
        self.state = state
        self.state_start = self.t
        self.state_until = self.t + duration
        self._pending = (LOSS_KIND_BY_STATE[state], station, reason)

    def _close_current(self) -> None:
        if self.state == STATE_PRODUCING or self._pending is None:
            return
        self.losses.append(
            LossEvent(
                start=round(self.state_start, 2),
                duration=round(self.t - self.state_start, 2),
                kind=self._pending[0],
                station=self._pending[1],
                reason=self._pending[2],
            )
        )
        self._pending = None

    def _back_to_producing(self) -> None:
        self._close_current()
        self.state = STATE_PRODUCING
        self.state_start = self.t

    # ------------------------------------------------------------ 主循环

    def tick(self) -> None:
        dt = self.cfg.tick_s
        self.t += dt

        if self.state != STATE_PRODUCING:
            if self.t >= self.state_until:
                self._back_to_producing()
            else:
                self._publish()
                return

        # 按调度进入各种损失状态
        if self.t >= self._next_planned:
            self._next_planned += self.cfg.planned_stop_every_s
            self._enter(STATE_PLANNED_STOP, self.cfg.planned_stop_s, "班中计划停机（保养/点检）")
        elif self.t >= self._next_changeover:
            self._next_changeover += self.cfg.changeover_every_s
            self._enter(STATE_CHANGEOVER, self.cfg.changeover_s, "换型（换产品型号）")
        elif self.t >= self._next_starve:
            self._next_starve += self.cfg.starve_every_s
            self._enter(STATE_STARVE, self.cfg.starve_s, "上道工序来料中断")
        elif self.t >= self._next_fault:
            station = self.rng.randint(1, self.cfg.stations)
            self._faulted_station = station
            self._next_fault = self.t + self.rng.expovariate(1.0 / self.cfg.mtbf_s)
            self._enter(STATE_FAULT, self.cfg.mttr_s, f"工位{station} 停线（随机故障）", station)
        else:
            # 正常产出
            if any(self.coils[: self.cfg.stations]):
                self._cycle_accum += dt
            actual_cycle = self.cfg.ideal_cycle_s * (1.0 + self.cfg.speed_loss)
            while self._cycle_accum >= actual_cycle:
                self._cycle_accum -= actual_cycle
                self.total += 1
                if self.rng.random() < self.cfg.reject_rate:
                    self.reject += 1

        self._publish()

    def _publish(self) -> None:
        """把当前状态写进寄存器，模拟 PLC 刷新过程映像。"""
        producing = self.state == STATE_PRODUCING
        for i in range(self.cfg.stations):
            enabled = bool(self.coils[i]) if i < len(self.coils) else True
            running = producing and enabled
            fault = self.state == STATE_FAULT and self._faulted_station == i + 1
            self.regs[W1_RUN + i * 2] = 1 if running else 0
            self.regs[W1_FAULT + i * 2] = 1 if fault else 0
        self.regs[TOTAL_COUNT] = self.total % 65536
        self.regs[REJECT_COUNT] = self.reject % 65536
        self.regs[LINE_STATE] = self.state
        self.regs[STATE_AGE] = int(max(0.0, self.t - self.state_start)) % 65536

    def run(self, seconds: float) -> "LineSim":
        steps = int(round(seconds / self.cfg.tick_s))
        for _ in range(steps):
            self.tick()
        return self

    # ------------------------------------------------------------ 汇总

    @property
    def good(self) -> int:
        return self.total - self.reject

    def loss_totals(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for ev in self.losses:
            out[ev.kind] = round(out.get(ev.kind, 0.0) + ev.duration, 2)
        return out

    def accounting_seconds(self) -> float:
        """已入账的时间：生产时间（用状态区间累计）+ 已记录的损失。"""
        produced = self._produced_seconds()
        return produced + sum(self.loss_totals().values())

    def _produced_seconds(self) -> float:
        """生产态停留的秒数 = 总时间 - 各类损失（含正在持续、尚未闭合的那段）。"""
        closed = sum(self.loss_totals().values())
        ongoing = 0.0
        if self.state != STATE_PRODUCING:
            ongoing = self.t - self.state_start
        return round(self.t - closed - ongoing, 2)
