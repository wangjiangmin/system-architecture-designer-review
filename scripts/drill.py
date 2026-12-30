#!/usr/bin/env python3
"""今日复习队列（只读，不写任何学习状态）。

用途：每天开场 3 分钟，回答"今天先背什么"，避免凭印象复习。

用法：
  python scripts/drill.py              # 今日 5 条
  python scripts/drill.py --limit 8    # 指定条数
  python scripts/drill.py --all        # 全部候选（按优先级）
  python scripts/drill.py --json       # 机器可读

队列来源（考点去重，一个考点只出一条）：
  1) 到期考点：state.json 的 review_due_at <= 今天（间隔重复已到期）
  2) 错项回炉：attempts.jsonl 里 wrong_reasons 非空的作答项，隔天回炉
  3) 冷却考点：超过 7 天没碰、但还没到期

数据只来自 .study/ 与 tutor/curriculum.json；本脚本不修改任何文件。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA = os.path.join(ROOT, ".study")
CURRICULUM = os.path.join(ROOT, "tutor", "curriculum.json")

STALE_DAYS = 7
WRONG_WINDOW_DAYS = 60  # 超过这个天数的旧错项不再进队列（多为早期诊断遗留）


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"[drill] JSON 解析失败 {path}: {exc}\n")
        return default


def load_attempts(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return rows


def parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def topic_names():
    data = load_json(CURRICULUM, {})
    topics = data.get("topics") or []
    names = {}
    if isinstance(topics, dict):
        topics = list(topics.values())
    for item in topics:
        tid = item.get("id") or item.get("topic_id")
        if tid:
            names[tid] = item.get("name") or tid
    return names


def build_queue(data_dir, today, wrong_window=WRONG_WINDOW_DAYS):
    state = load_json(os.path.join(data_dir, "state.json"), {})
    raw_topics = state.get("topics") or {}
    if isinstance(raw_topics, list):
        raw_topics = {t.get("topic_id"): t for t in raw_topics if t.get("topic_id")}
    attempts = load_attempts(os.path.join(data_dir, "attempts.jsonl"))
    names = topic_names()

    # 每个考点最近的错项（带错因），按作答时间倒序保留 2 条
    wrong_by_topic = {}
    for row in attempts:
        tid = row.get("topic_id")
        if not tid or not row.get("wrong_reasons"):
            continue
        wrong_by_topic.setdefault(tid, []).append(row)
    for tid in wrong_by_topic:
        wrong_by_topic[tid].sort(key=lambda r: r.get("at") or "", reverse=True)
        wrong_by_topic[tid] = wrong_by_topic[tid][:2]

    queue = []
    for tid, topic in raw_topics.items():
        if not isinstance(topic, dict):
            continue
        last_dt = parse_dt(topic.get("last_attempt_at"))
        due_dt = parse_dt(topic.get("review_due_at"))
        if last_dt is None and due_dt is None:
            continue
        last_day = last_dt.date() if last_dt else None
        days_since = (today - last_day).days if last_day else 999

        wrongs = wrong_by_topic.get(tid, [])
        reasons = []
        for row in wrongs:
            for reason in row.get("wrong_reasons") or []:
                if reason not in reasons:
                    reasons.append(reason)

        score = None
        max_score = None
        latest = attempts[-1] if attempts else None
        for row in reversed(attempts):
            if row.get("topic_id") == tid:
                score, max_score = row.get("score"), row.get("max_score")
                latest = row
                break

        # 错项回炉的"新鲜度"：以最近一次错项作答日为准，越近越优先
        wrong_age = None
        if wrongs:
            latest_wrong = max((r.get("at") or "") for r in wrongs)
            latest_wrong_dt = parse_dt(latest_wrong)
            if latest_wrong_dt:
                wrong_age = (today - latest_wrong_dt.date()).days

        kind, priority = None, 0.0
        if due_dt and due_dt.date() <= today:
            overdue = (today - due_dt.date()).days
            kind = "到期"
            priority = 1000 + min(overdue, 60)
        elif reasons and days_since >= 1 and (wrong_age is None or wrong_age <= wrong_window):
            kind = "错项回炉"
            priority = 500 + max(0, 60 - (wrong_age or 60))
        elif days_since >= STALE_DAYS:
            kind = "冷却"
            priority = 100 + min(days_since, 60)
        if kind is None:
            continue

        facets = sorted({r.get("facet") for r in (wrongs or []) if r.get("facet")})
        if not facets and latest:
            facets = [latest.get("facet")] if latest.get("facet") else []

        queue.append(
            {
                "topic_id": tid,
                "name": names.get(tid, tid),
                "kind": kind,
                "priority": priority,
                "days_since": days_since,
                "facet": ",".join(facets),
                "wrong_reasons": reasons,
                "last_score": score,
                "last_max": max_score,
                "last_at": topic.get("last_attempt_at"),
                "review_due_at": topic.get("review_due_at"),
                "wrong_items": [
                    {"item_id": r.get("item_id"), "score": r.get("score"), "at": r.get("at")}
                    for r in wrongs
                ],
            }
        )

    queue.sort(key=lambda q: (-q["priority"], q["days_since"] * -1))
    return queue


def main():
    ap = argparse.ArgumentParser(description="今日复习队列（只读）")
    ap.add_argument("--limit", type=int, default=5, help="输出条数，默认 5")
    ap.add_argument("--all", action="store_true", help="输出全部候选")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--data-dir", default=DEFAULT_DATA, help="学习状态目录，默认 .study")
    ap.add_argument("--wrong-window", type=int, default=WRONG_WINDOW_DAYS,
                    help=f"错项回炉只取最近 N 天，默认 {WRONG_WINDOW_DAYS}")
    args = ap.parse_args()

    today = date.today()
    queue = build_queue(args.data_dir, today, args.wrong_window)
    if not args.all:
        queue = queue[: args.limit]

    if args.json:
        print(json.dumps({"date": today.isoformat(), "items": queue}, ensure_ascii=False, indent=2))
        return 0

    if not queue:
        print(f"[drill] {today} 无到期/错项/冷却考点，可以开新知识点。")
        return 0

    print(f"今日复习队列 {today}（{len(queue)} 条）")
    for idx, item in enumerate(queue, 1):
        score = ""
        if item["last_score"] is not None:
            score = f"上次 {item['last_score']}/{item['last_max']}"
        print(
            f"{idx}. [{item['kind']}] {item['name']}（{item['topic_id']}）"
            f" | facet: {item['facet'] or '-'} | {score} | {item['days_since']} 天前"
        )
        if item["review_due_at"]:
            print(f"   到期日: {item['review_due_at'][:10]}")
        if item["wrong_reasons"]:
            print(f"   错因: {', '.join(item['wrong_reasons'])}")
        for w in item["wrong_items"][:2]:
            got = f"{w['score']}" if w["score"] is not None else "-"
            print(f"   回炉: {w['item_id']}（{w['at'][:10]}，得 {got}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
