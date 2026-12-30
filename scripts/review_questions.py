#!/usr/bin/env python3
"""AI 自命题/变式题的周复查工具（只读 + 可选写报告）。

用法：
  python scripts/review_questions.py --data-dir .study                 # 预览统计
  python scripts/review_questions.py --data-dir .study --write         # 写报告到 .study/复查/
  python scripts/review_questions.py --data-dir .study --recent 15     # 列出近 15 天用过的题目（防重复）

设计目的（2026-12-26 用户要求）：
  1. 每日教案允许复用题库，但必须做变式；变式/自命题以 `AI-<YYYYMMDD>-nn` 编号记入 attempts。
  2. 每周固定时间抽查一次 AI 题，防止「提问混乱、考点不明」。
  3. 同时给出近 N 天的题目复用清单，落实「同一题 15 天内不得原样重复」。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

AI_PREFIX = "AI-"


@dataclass
class Row:
    raw: dict

    @property
    def at(self) -> str:
        return str(self.raw.get("at") or "")

    @property
    def item_id(self) -> str:
        return str(self.raw.get("item_id") or "")

    @property
    def topic(self) -> str:
        return str(self.raw.get("topic_id") or "")

    @property
    def correct(self) -> bool | None:
        value = self.raw.get("correct")
        return value if isinstance(value, bool) else None


def load_rows(data_dir: Path) -> list[Row]:
    path = data_dir / "attempts.jsonl"
    if not path.is_file():
        print(f"未找到 {path}：先跑一次 tutor.py 记录再来复查。", file=sys.stderr)
        raise SystemExit(2)
    rows: list[Row] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(Row(json.loads(line)))
        except json.JSONDecodeError:
            continue
    return rows


def is_ai(row: Row) -> bool:
    return row.item_id.upper().startswith(AI_PREFIX)


def recent_usage(rows: list[Row], days: int) -> list[tuple[str, list[str]]]:
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    seen: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        if row.at[:10] >= cutoff and row.item_id:
            seen[row.item_id].append(row.at[:10])
    return sorted(((k, sorted(set(v))) for k, v in seen.items()), key=lambda kv: -len(kv[1]))


def direction_usage(data_dir: Path, days: int, today: date | None = None) -> list[dict[str, str | bool | None]]:
    """汇总近 N 天出题单（优先）与 rotation.json 的已排方向。

    规则：同一考点的新题方向必须避开最近 2 次出现过的方向；只有候选方向不足时
    才允许同方向，且出题单必须显式标注 direction_reuse。账本只留最近 3 条，
    因此有出题单时以完整出题单为准，避免把同一条重复计入。
    """
    today = today or date.today()
    cutoff = today - timedelta(days=days)
    events: list[dict[str, object]] = []
    planned_keys: set[tuple[str, str, str, str]] = set()

    def key(row: dict[str, str]) -> tuple[str, str, str, str]:
        return (row["date"], row["topic_id"], row["direction"], str(row.get("item_id") or ""))

    plan_dir = data_dir / "question_plans"
    if plan_dir.is_dir():
        for path in sorted(plan_dir.glob("*.json")):
            try:
                day = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if not (cutoff <= day <= today):
                continue
            try:
                plan = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for idx, slot in enumerate(plan.get("slots", []) if isinstance(plan, dict) else []):
                if not isinstance(slot, dict) or not slot.get("direction"):
                    continue
                row = {
                    "date": day.isoformat(), "topic_id": str(slot.get("topic_id") or ""),
                    "topic_name": str(slot.get("topic_name") or slot.get("topic_id") or ""),
                    "direction": str(slot.get("direction")), "item_id": str(slot.get("item_id") or ""),
                    "source": "出题单", "explicit": bool(slot.get("direction_reuse")),
                    "slot_id": str(slot.get("slot_id") or ""),
                }
                k = key(row)
                planned_keys.add(k)
                events.append({**row, "_order": (day.isoformat(), 1, idx)})
    ledger_path = data_dir / "rotation.json"
    if ledger_path.is_file():
        try:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            ledger = {}
        for tid, entry in (ledger.get("topics", {}) if isinstance(ledger, dict) else {}).items():
            rows = entry.get("recent", []) if isinstance(entry, dict) else []
            for idx, row in enumerate(rows):
                if not isinstance(row, dict) or not row.get("direction"):
                    continue
                try:
                    day = date.fromisoformat(str(row.get("date"))[:10])
                except ValueError:
                    continue
                if not (cutoff <= day <= today):
                    continue
                normalized = {
                    "date": day.isoformat(), "topic_id": str(tid), "topic_name": str(tid),
                    "direction": str(row.get("direction")), "item_id": str(row.get("item_id") or ""),
                    "source": "rotation账本", "explicit": None, "slot_id": "",
                }
                k = key(normalized)
                # 只跳过已由出题单覆盖的条目；账本自身的同日同方向重复仍要计入复查。
                if k in planned_keys:
                    continue
                events.append({**normalized, "_order": (day.isoformat(), 0, idx)})
    events.sort(key=lambda e: e["_order"])
    recent: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=2))
    used_today: dict[str, set[str]] = defaultdict(set)
    last_day: dict[str, str] = {}
    repeats: list[dict[str, object]] = []
    for event in events:
        tid = str(event["topic_id"])
        direction = str(event["direction"])
        day_text = str(event["date"])
        if last_day.get(tid) != day_text:
            used_today[tid] = set()
            last_day[tid] = day_text
        if direction in recent[tid] or direction in used_today[tid]:
            repeats.append({k: v for k, v in event.items() if k != "_order"})
        recent[tid].append(direction)
        used_today[tid].add(direction)
    return repeats


def render_report(rows: list[Row], days: int, review_days: int, data_dir: Path | None = None,
                  today: date | None = None) -> str:
    today = today or date.today()
    cutoff = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
              - timedelta(days=days)).strftime("%Y-%m-%d")
    window = [r for r in rows if r.at[:10] >= cutoff]
    ai_rows = [r for r in window if is_ai(r)]
    by_day: dict[str, list[Row]] = defaultdict(list)
    for row in ai_rows:
        by_day[row.at[:10]].append(row)

    lines: list[str] = []
    lines.append(f"# AI 题周复查 · {today.isoformat()}")
    lines.append("")
    lines.append(f"- 统计窗口：近 {days} 天（{cutoff} 起）")
    lines.append(f"- 窗口内作答事件：{len(window)} 条；其中 AI 自命题/变式题：{len(ai_rows)} 条"
                 f"（占比 {len(ai_rows) * 100 // max(len(window), 1)}%）")
    lines.append("")
    lines.append("## 一、AI 题按日分布")
    lines.append("")
    lines.append("| 日期 | AI 题数 | 平均正确率 |")
    lines.append("|---|---|---|")
    for day in sorted(by_day):
        items = by_day[day]
        graded = [bool(r.correct) for r in items if r.correct is not None]
        rate = f"{sum(graded) * 100 // len(graded)}%" if graded else "—"
        lines.append(f"| {day} | {len(items)} | {rate} |")
    lines.append("")
    lines.append("## 二、待抽查清单（按日期倒序，抽查 ≥3 条）")
    lines.append("")
    if not ai_rows:
        lines.append("窗口内没有 AI 题记录：教案里的 AI 题位是否都落成了题？请检查。")
    for row in sorted(ai_rows, key=lambda r: r.at, reverse=True)[:40]:
        mark = "✓" if row.correct else ("✗" if row.correct is False else "·")
        lines.append(f"- [ ] {row.at[:16]} · `{row.item_id}` · {row.topic} · {mark}")
    lines.append("")
    lines.append("## 三、复查口径（逐条打勾，不合格就重写题目）")
    lines.append("")
    lines.append("- [ ] **考点唯一**：一道题只考一个考点，题干里没有并列的两个概念")
    lines.append("- [ ] **答案唯一**：正确答案唯一，干扰项不是'也对'")
    lines.append("- [ ] **无二义**：题干无歧义表述（'尽量'『适当』这类词必须换成数字）")
    lines.append("- [ ] **有出处**：能指到 `exam-bank/xx.md#n`、真题年份题号或可核验 URL")
    lines.append("- [ ] **变式变量可追溯**：注明改了哪个变量（规模/约束/视角/故障注入/成本口径）")
    lines.append("")
    lines.append("## 四、近 %d 天题目复用情况（同一题不得原样重复）" % days)
    lines.append("")
    reuse = [(k, v) for k, v in recent_usage(rows, days) if len(v) > 1]
    if not reuse:
        lines.append("没有重复使用的题目。")
    for item_id, dates in reuse:
        lines.append(f"- ⚠️ `{item_id}` 在 {len(dates)} 天出现：{'、'.join(dates)}")
    lines.append("")
    lines.append(f"## 五、方向轮换复查（近 {days} 天）")
    lines.append("")
    lines.append("规则：同一考点的新题方向须避开最近 2 次出现过的方向；仅当候选方向不足时可复用，且出题单应显式标 `direction_reuse`。")
    direction_repeats = direction_usage(data_dir, days, today) if data_dir is not None else []
    if not direction_repeats:
        lines.append("- 未发现重复方向。")
    else:
        for event in direction_repeats:
            if event["explicit"] is True:
                verdict = "已在出题单显式标注（候选方向不足）"
            elif event["explicit"] is False:
                verdict = "⚠️ 出题单未标注复用，需复查是否真的候选不足"
            else:
                verdict = "⚠️ 来自轮换账本，请对照当日出题单/教案确认已显式标注"
            ident = f" `{event['item_id']}`" if event["item_id"] else " 待命题"
            lines.append(f"- {event['date']} `{event['topic_id']}`｜{event['direction']}｜{ident}｜{event['source']}｜{verdict}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI 题周复查")
    parser.add_argument("--data-dir", default=".study")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--recent", type=int, default=0, help="只看近 N 天用过的题目（防重复清单）")
    parser.add_argument("--write", action="store_true", help="把报告写到 .study/复查/")
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    rows = load_rows(data_dir)

    if args.recent:
        for item_id, dates in recent_usage(rows, args.recent):
            if len(dates) > 1 or is_ai(Row({"item_id": item_id})):
                print(f"{item_id}\t{len(dates)} 天\t{'、'.join(dates)}")
        return 0

    report = render_report(rows, args.days, args.days, data_dir=data_dir)
    if not args.write:
        print(report)
        return 0

    target_dir = data_dir / "复查"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{date.today().isoformat()}-AI题复查.md"
    target.write_text(report, encoding="utf-8")
    print(f"报告已写入 {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
