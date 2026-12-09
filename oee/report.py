"""把 OEE 结果写成能直接贴进周报的东西：Markdown 报告 + CSV。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .engine import ShiftResult, grade

BAR_CHARS = "▁▂▃▄▅▆▇█"


def _bar(ratio: float, width: int = 28) -> str:
    filled = int(round(max(0.0, min(1.0, ratio)) * width))
    return "█" * filled + "·" * (width - filled)


def render_markdown(result: ShiftResult, title: str = "产线 OEE 班次报告") -> str:
    oee = result.oee
    hours = result.shift_seconds / 3600.0
    lines: list[str] = []
    add = lines.append

    add(f"# {title}")
    add("")
    add(f"班次时长 **{hours:.1f} h**（{result.shift_seconds:.0f} s）｜ 计划生产时间 **{result.planned_time:.0f} s**"
        f"｜ 运行时间 **{result.run_time:.0f} s**")
    add("")
    add("## 一、OEE 三要素")
    add("")
    add("| 指标 | 数值 | 算式 | 直观感受 |")
    add("| --- | --- | --- | --- |")
    add(f"| 可用率 A | **{oee.availability:.1%}** | 运行 {result.run_time:.0f}s ÷ 计划 {result.planned_time:.0f}s | `{_bar(oee.availability)}` |")
    add(f"| 性能 P | **{oee.performance:.1%}** | 标准节拍 {oee.ideal_cycle:.1f}s × {oee.total_count} 件 ÷ 运行 {result.run_time:.0f}s | `{_bar(oee.performance)}` |")
    add(f"| 良率 Q | **{oee.quality:.1%}** | 良品 {oee.good_count} ÷ 总产 {oee.total_count} | `{_bar(oee.quality)}` |")
    add(f"| **OEE** | **{oee.value:.1%}**（{grade(oee.value)}） | A × P × Q | `{_bar(oee.value)}` |")
    add("")
    add("## 二、时间都去哪了")
    add("")
    add("| 类别 | 秒 | 占计划生产时间 |")
    add("| --- | --- | --- |")
    for name, seconds in result.losses.as_dict().items():
        share = result.loss_share().get(name, 0.0)
        add(f"| {name} | {seconds:.0f} | {share:.1%} |")
    add(f"| 合计损失 | {result.losses.total:.0f} | {result.losses.total / result.planned_time:.1%} |" if result.planned_time else "| 合计损失 | 0 | 0 |")
    add("")
    add("## 三、帕累托：先改哪个")
    add("")
    pareto = result.losses.pareto()
    if pareto:
        base = max(v for _, v in pareto) or 1.0
        add("| 损失 | 秒 | 相对占比 |")
        add("| --- | --- | --- |")
        for name, seconds in pareto:
            add(f"| {name} | {seconds:.0f} | `{_bar(seconds / base, 24)}` |")
        worst, worst_s = pareto[0]
        add("")
        add(f"**结论**：最大单项损失是「{worst}」（{worst_s:.0f} s，"
            f"占不可用时间 {worst_s / (result.losses.unplanned_total or 1):.1%}）。"
            f"优先动它——同样的手段能换回最多的可用时间。")
    else:
        add("本班次没有记录到时间损失。")
    add("")
    add("## 四、事件流水（前 20 条）")
    add("")
    add("| 开始(s) | 时长(s) | 类型 | 工位 | 原因 |")
    add("| --- | --- | --- | --- | --- |")
    for ev in result.events[:20]:
        add(f"| {ev.start:.1f} | {ev.duration:.1f} | {ev.kind} | {ev.station or '—'} | {ev.reason} |")
    if len(result.events) > 20:
        add(f"| … | | | | 另有 {len(result.events) - 20} 条 |")
    add("")
    add("> 口径说明：计划生产时间 = 班次时长 − 计划停机 − 换型；运行时间 = 计划生产时间 − 故障 − 待料。")
    add("> 换型算计划内损失，不计入可用率分母——如果公司口径把换型算损失，改 `compute_shift` 一行即可。")
    add("")
    return "\n".join(lines)


def write_csv(result: ShiftResult, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["类别", "名称", "数值"])
        w.writerow(["时间", "班次时长_s", f"{result.shift_seconds:.1f}"])
        w.writerow(["时间", "计划生产时间_s", f"{result.planned_time:.1f}"])
        w.writerow(["时间", "运行时间_s", f"{result.run_time:.1f}"])
        for name, seconds in result.losses.as_dict().items():
            w.writerow(["损失", name, f"{seconds:.1f}"])
        w.writerow(["OEE", "可用率A", f"{result.oee.availability:.4f}"])
        w.writerow(["OEE", "性能P", f"{result.oee.performance:.4f}"])
        w.writerow(["OEE", "良率Q", f"{result.oee.quality:.4f}"])
        w.writerow(["OEE", "OEE", f"{result.oee.value:.4f}"])
        w.writerow(["产量", "总产量", result.oee.total_count])
        w.writerow(["产量", "良品", result.oee.good_count])
    return p


def write_json(result: ShiftResult, path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "shift_seconds": result.shift_seconds,
        "planned_time": round(result.planned_time, 1),
        "run_time": round(result.run_time, 1),
        "oee": result.oee.summary(),
        "grade": grade(result.oee.value),
        "counts": {"total": result.oee.total_count, "good": result.oee.good_count},
        "losses": result.losses.as_dict(),
        "events": [
            {"start": e.start, "duration": e.duration, "kind": e.kind, "station": e.station, "reason": e.reason}
            for e in result.events
        ],
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
