"""OEE 口径测试：手算一组数，跟程序比；再测分档和帕累托。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oee.engine import LossBreakdown, OEE, compute_shift, grade  # noqa: E402
from oee.line import LossEvent  # noqa: E402


class TestOEEMath(unittest.TestCase):
    def test_hand_calculated_case(self):
        """班次 3600s：计划停机 600s、故障 300s、理想节拍 10s、产 250、良 240。

        计划时间 = 3600 - 600 = 3000
        运行时间 = 3000 - 300 = 2700
        A = 2700/3000 = 0.90
        P = 10*250/2700 = 0.9259
        Q = 240/250 = 0.96
        OEE = 0.90 * 0.9259 * 0.96 ≈ 0.7998
        """
        events = [
            LossEvent(100, 600, "planned", None, "班前保养"),
            LossEvent(900, 300, "fault", 1, "变频器故障"),
        ]
        r = compute_shift(3600, 250, 240, 10.0, events)
        self.assertAlmostEqual(r.planned_time, 3000, delta=0.01)
        self.assertAlmostEqual(r.run_time, 2700, delta=0.01)
        self.assertAlmostEqual(r.oee.availability, 0.90, places=4)
        self.assertAlmostEqual(r.oee.performance, 10 * 250 / 2700, places=4)
        self.assertAlmostEqual(r.oee.quality, 0.96, places=4)
        self.assertAlmostEqual(r.oee.value, 0.90 * (2500 / 2700) * 0.96, places=4)

    def test_oee_is_product_of_three(self):
        r = compute_shift(7200, 500, 480, 11.0, [LossEvent(0, 900, "changeover", None, "换型")])
        self.assertAlmostEqual(
            r.oee.value, r.oee.availability * r.oee.performance * r.oee.quality, places=6
        )

    def test_no_production_means_zero(self):
        r = compute_shift(3600, 0, 0, 10.0, [LossEvent(0, 3600, "fault", None, "全停")])
        self.assertEqual(r.oee.value, 0.0)
        self.assertEqual(r.oee.quality, 0.0)

    def test_empty_shift_does_not_divide_by_zero(self):
        r = compute_shift(0, 0, 0, 10.0, [])
        self.assertEqual(r.oee.availability, 0.0)
        self.assertEqual(r.oee.performance, 0.0)

    def test_loss_share_sums_under_one(self):
        events = [
            LossEvent(0, 300, "planned", None, "保养"),
            LossEvent(300, 200, "changeover", None, "换型"),
            LossEvent(500, 400, "fault", 2, "气缸"),
            LossEvent(900, 100, "starve", None, "待料"),
        ]
        r = compute_shift(7200, 300, 290, 12.0, events)
        self.assertLessEqual(sum(r.loss_share().values()), 1.0 + 1e-9)


class TestBreakdownAndGrade(unittest.TestCase):
    def test_breakdown_groups(self):
        b = LossBreakdown(planned=100, changeover=50, fault=300, starve=20)
        self.assertEqual(b.planned_total, 150)
        self.assertEqual(b.unplanned_total, 320)
        self.assertEqual(b.total, 470)

    def test_pareto_sorted_desc(self):
        b = LossBreakdown(fault=300, starve=20)
        self.assertEqual(b.pareto()[0][0], "故障")

    def test_grade_bands(self):
        self.assertEqual(grade(0.86), "世界级")
        self.assertEqual(grade(0.85), "世界级")
        self.assertEqual(grade(0.72), "良好")
        self.assertEqual(grade(0.50), "及格")
        self.assertEqual(grade(0.10), "偏低")

    def test_oee_summary_keys(self):
        o = OEE(planned_time=1000, run_time=900, ideal_cycle=10, total_count=80, good_count=78)
        summary = o.summary()
        self.assertEqual(set(summary), {"可用率 A", "性能 P", "良率 Q", "OEE"})


if __name__ == "__main__":
    unittest.main()
