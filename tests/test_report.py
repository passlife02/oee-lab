"""报表层测试：内容结构 + Windows 中文控制台（GBK）可编码。

真实踩过的坑：口径说明里用了数学减号“−”（U+2212），
在 cp936 控制台下 `python -m oee.cli simulate` 直接 UnicodeEncodeError 崩掉——
文件都还没来得及写。这条用例把那个字符永久挡在门外。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oee.engine import compute_shift  # noqa: E402
from oee.line import LineConfig, LineSim  # noqa: E402
from oee.report import render_markdown, write_csv, write_json  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "out" / ".tmp"


def result_of(seed: int = 7):
    cfg = LineConfig(seed=seed)
    sim = LineSim(cfg).run(3600)
    return compute_shift(sim.t, sim.total, sim.good, cfg.ideal_cycle_s, sim.losses)


class TestMarkdown(unittest.TestCase):
    def test_four_sections_present(self):
        md = render_markdown(result_of())
        for title in ("OEE 三要素", "时间都去哪了", "帕累托", "事件流水"):
            self.assertIn(title, md)

    def test_gbk_encodable(self):
        """GBK 编不出来就等于在中文 Windows 上一跑就崩。"""
        render_markdown(result_of()).encode("gbk")

    def test_no_math_minus(self):
        md = render_markdown(result_of())
        self.assertNotIn("\u2212", md, "报表里禁止出现 U+2212，GBK 无此字符")

    def test_empty_shift_still_renders(self):
        r = compute_shift(0, 0, 0, 10.0, [])
        md = render_markdown(r)
        self.assertIn("OEE 三要素", md)
        md.encode("gbk")


class TestWriters(unittest.TestCase):
    def test_csv_and_json(self):
        r = result_of()
        OUT.mkdir(parents=True, exist_ok=True)
        c = write_csv(r, OUT / "shift.csv")
        j = write_json(r, OUT / "oee.json")
        self.assertGreater(c.stat().st_size, 0)
        text = j.read_text(encoding="utf-8")
        self.assertIn('"OEE"', text)
        self.assertIn('"grade"', text)


if __name__ == "__main__":
    unittest.main()
