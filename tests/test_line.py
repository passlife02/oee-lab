"""产线仿真自身的对账：时间、产量、损失必须自洽，否则 OEE 全是假的。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oee.line import (  # noqa: E402
    LINE_STATE,
    REG_COUNT,
    STATE_CHANGEOVER,
    STATE_FAULT,
    STATE_PLANNED_STOP,
    STATE_PRODUCING,
    STATE_STARVE,
    LineConfig,
    LineSim,
)


class TestAccounting(unittest.TestCase):
    def test_time_adds_up(self):
        """生产时间 + 各类损失 ≈ 仿真总时长（浮点容差 1 s）。"""
        sim = LineSim(LineConfig(seed=3)).run(7200)
        produced = sim._produced_seconds()
        losses = sum(sim.loss_totals().values())
        self.assertAlmostEqual(produced + losses, 7200, delta=1.0)

    def test_count_matches_production_time(self):
        """产量必须能由生产时间和有效节拍反推出来，多一件都算错。"""
        cfg = LineConfig(seed=3, ideal_cycle_s=12.0, speed_loss=0.10)
        sim = LineSim(cfg).run(7200)
        expected = int(sim._produced_seconds() / (cfg.ideal_cycle_s * 1.10))
        self.assertLessEqual(abs(sim.total - expected), 1)

    def test_losses_are_non_negative_and_typed(self):
        sim = LineSim(LineConfig(seed=11)).run(3600)
        for kind, seconds in sim.loss_totals().items():
            self.assertIn(kind, {"planned", "changeover", "fault", "starve"})
            self.assertGreaterEqual(seconds, 0.0)
        self.assertTrue(all(ev.duration > 0 for ev in sim.losses))

    def test_same_seed_same_result(self):
        a = LineSim(LineConfig(seed=5)).run(1800)
        b = LineSim(LineConfig(seed=5)).run(1800)
        self.assertEqual(a.total, b.total)
        self.assertEqual(a.good, b.good)
        self.assertEqual(len(a.losses), len(b.losses))

    def test_different_seed_differs(self):
        a = LineSim(LineConfig(seed=5)).run(3600)
        b = LineSim(LineConfig(seed=6)).run(3600)
        self.assertNotEqual((a.total, a.good), (b.total, b.good))


class TestStateMachine(unittest.TestCase):
    def test_registers_synced_every_tick(self):
        sim = LineSim(LineConfig(seed=2))
        for _ in range(500):
            sim.tick()
            self.assertEqual(len(sim.regs), REG_COUNT)
            self.assertGreaterEqual(sim.regs[LINE_STATE], 0)
            self.assertLessEqual(sim.regs[LINE_STATE], 4)

    def test_no_production_during_fault(self):
        """故障期间产量不能涨——这条挂了就说明状态机漏了产出闸门。"""
        cfg = LineConfig(seed=4, mtbf_s=200, mttr_s=60, planned_stop_every_s=10**9,
                         changeover_every_s=10**9, starve_every_s=10**9)
        sim = LineSim(cfg)
        fault_ticks = 0
        before = 0
        for _ in range(4000):
            sim.tick()
            if sim.state == STATE_FAULT:
                fault_ticks += 1
                self.assertEqual(sim.total, before, "故障期间的产量发生了变化")
            before = sim.total
        self.assertGreater(fault_ticks, 0, "这组参数没有触发过故障，用例无效")

    def test_all_states_reachable(self):
        cfg = LineConfig(seed=8, planned_stop_every_s=300, changeover_every_s=600,
                         starve_every_s=240, mtbf_s=500, mttr_s=30)
        sim = LineSim(cfg)
        seen = set()
        for _ in range(6000):
            sim.tick()
            seen.add(sim.state)
        self.assertTrue({STATE_PRODUCING, STATE_PLANNED_STOP, STATE_CHANGEOVER,
                         STATE_FAULT, STATE_STARVE} <= seen, f"只出现了 {seen}")

    def test_reject_rate_bounds(self):
        sim = LineSim(LineConfig(seed=9)).run(8 * 3600)
        rate = sim.reject / sim.total
        self.assertGreater(rate, 0.0)
        self.assertLess(rate, 0.12)


if __name__ == "__main__":
    unittest.main()
