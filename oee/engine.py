"""OEE 计算：把仿真/采集到的时间与产量，算成可用率 × 性能 × 良率。

为什么要单独一层：OEE 最容易算错的地方不是乘法，而是三个分母的定义：

    A（可用率） = 运行时间 / 计划生产时间
    P（性能）   = 标准节拍 × 产量 / 运行时间
    Q（良率）   = 良品数 / 总产量

其中"计划生产时间"要扣掉计划停机与换型，"运行时间"再扣掉故障与待料。
口径写错，OEE 能虚高十个百分点——而且看不出来，因为数字本身是"合理"的。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .line import LossEvent


@dataclass
class OEE:
    planned_time: float       # 计划生产时间（秒）
    run_time: float           # 运行时间（秒）
    ideal_cycle: float        # 标准节拍（秒/件）
    total_count: int          # 总产量
    good_count: int           # 良品数

    @property
    def availability(self) -> float:
        return self.run_time / self.planned_time if self.planned_time else 0.0

    @property
    def performance(self) -> float:
        if not self.run_time:
            return 0.0
        return self.ideal_cycle * self.total_count / self.run_time

    @property
    def quality(self) -> float:
        return self.good_count / self.total_count if self.total_count else 0.0

    @property
    def value(self) -> float:
        return self.availability * self.performance * self.quality

    def summary(self) -> dict[str, float]:
        return {
            "可用率 A": round(self.availability, 4),
            "性能 P": round(self.performance, 4),
            "良率 Q": round(self.quality, 4),
            "OEE": round(self.value, 4),
        }


@dataclass
class LossBreakdown:
    """时间损失结构，可直接做帕累托排序。"""

    planned: float = 0.0       # 计划停机
    changeover: float = 0.0    # 换型
    fault: float = 0.0         # 故障
    starve: float = 0.0        # 待料

    @property
    def planned_total(self) -> float:
        return self.planned + self.changeover

    @property
    def unplanned_total(self) -> float:
        return self.fault + self.starve

    @property
    def total(self) -> float:
        return self.planned_total + self.unplanned_total

    def as_dict(self) -> dict[str, float]:
        return {
            "计划停机": round(self.planned, 1),
            "换型": round(self.changeover, 1),
            "故障": round(self.fault, 1),
            "待料": round(self.starve, 1),
        }

    def pareto(self) -> list[tuple[str, float]]:
        """按损失从大到小排；计划类损失（计划停机、换型）不参与，除非只剩它们。"""
        items = sorted(((k, v) for k, v in self.as_dict().items()), key=lambda kv: -kv[1])
        return [(k, round(v, 1)) for k, v in items if v > 0 and k not in ("计划停机", "换型")] or [
            (k, round(v, 1)) for k, v in items if v > 0
        ]


@dataclass
class ShiftResult:
    shift_seconds: float
    planned_time: float
    run_time: float
    oee: OEE
    losses: LossBreakdown
    events: list[LossEvent] = field(default_factory=list)

    def loss_share(self) -> dict[str, float]:
        """各类损失占计划生产时间的比例，用于帕累托图。"""
        if not self.planned_time:
            return {}
        return {k: round(v / self.planned_time, 4) for k, v in self.losses.as_dict().items()}


def compute_shift(
    shift_seconds: float,
    total_count: int,
    good_count: int,
    ideal_cycle: float,
    events: list[LossEvent],
) -> ShiftResult:
    """从"班次时长 + 产量 + 损失事件"算出整个班次的 OEE。

    planned_time = 班次时长 - 计划内损失（计划停机、换型）
    run_time     = planned_time - 计划外损失（故障、待料）
    """
    losses = LossBreakdown()
    for ev in events:
        if ev.kind == "planned":
            losses.planned += ev.duration
        elif ev.kind == "changeover":
            losses.changeover += ev.duration
        elif ev.kind == "fault":
            losses.fault += ev.duration
        elif ev.kind == "starve":
            losses.starve += ev.duration

    planned_time = max(0.0, shift_seconds - losses.planned_total)
    run_time = max(0.0, planned_time - losses.unplanned_total)

    oee = OEE(
        planned_time=planned_time,
        run_time=run_time,
        ideal_cycle=ideal_cycle,
        total_count=total_count,
        good_count=good_count,
    )
    return ShiftResult(
        shift_seconds=shift_seconds,
        planned_time=planned_time,
        run_time=run_time,
        oee=oee,
        losses=losses,
        events=list(events),
    )


def grade(oee_value: float) -> str:
    """行业常见的 OEE 分档：世界级 85%、良好 60%、及格 40%。"""
    if oee_value >= 0.85:
        return "世界级"
    if oee_value >= 0.60:
        return "良好"
    if oee_value >= 0.40:
        return "及格"
    return "偏低"
