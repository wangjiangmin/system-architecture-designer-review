#!/usr/bin/env python3
"""每日出题单：30 道单选 + 2 道案例 + 1 段论文，配额与方向轮换可审计。

出题单只安排“考什么、考哪个方向、用哪道已有 AI 题或待补题”，不下发答案。
AI 题库不足时保留槽位并明确标为 to_generate，绝不把判断题/模板充作新题。
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]

SINGLE_TOTAL = 30
CASE_TOTAL = 2
ESSAY_TOTAL = 1
TOTAL_SLOTS = SINGLE_TOTAL + CASE_TOTAL + ESSAY_TOTAL
QUOTAS = OrderedDict([
    ("today_points", (10, "今日知识点")),
    ("due_review", (8, "到期复习")),
    ("wrong_retrain", (6, "错题重训")),
    ("overdue_or_untouched", (6, "逾期/未碰")),
])
SECTION_INFO = {
    "single_choice": ("单选", "单选"),
    "case": ("案例", "案例"),
    "essay": ("论文段", "论文"),
}
MAX_ONE_DAY = 6
MAX_TWO_DAYS = 10
BANK_REUSE_DAYS = 15
GENERIC_DIRECTIONS = {
    "single_choice": ["核心概念与适用边界", "典型场景与方案取舍", "常见误区与易混点"],
    "case": ["业务场景与约束识别", "架构决策与质量属性", "风险取舍与改进措施"],
    "essay": ["论点与架构判断", "项目实践与反思", "量化成效与演进"],
}


def subject_of(topic_id: str) -> str:
    tid = str(topic_id or "")
    if tid.startswith("C"):
        return "case"
    if tid.startswith("P"):
        return "essay"
    return "comprehensive"


def select_teaching(payload: dict[str, Any], essay_day: bool = False, top: int = 3) -> list[dict[str, Any]]:
    """从推荐结果取综合/案例/论文三个教学角色，不足时角色让位但逐项标明。"""
    recs = (payload.get("recommendations") or payload.get("recommended")) if isinstance(payload, dict) else []
    recs = [r for r in recs if isinstance(r, dict) and (r.get("topic_id") or r.get("id"))]
    order = ["essay", "comprehensive", "case"] if essay_day else ["comprehensive", "case", "essay"]
    role_name = {"comprehensive": "综合知识", "case": "案例分析", "essay": "论文"}
    selected: list[dict[str, Any]] = []
    used: set[str] = set()
    for subject in order:
        for rec in recs:
            tid = str(rec.get("topic_id") or rec.get("id"))
            if tid not in used and subject_of(tid) == subject:
                item = dict(rec)
                item["topic_id"] = tid
                item["subject"] = subject
                item["role"] = role_name[subject]
                item["_reserved"] = False
                selected.append(item)
                used.add(tid)
                break
        if len(selected) >= max(1, top):
            break
    for rec in recs:
        if len(selected) >= max(1, top):
            break
        tid = str(rec.get("topic_id") or rec.get("id"))
        if tid in used:
            continue
        subject = subject_of(tid)
        item = dict(rec)
        item["topic_id"] = tid
        item["subject"] = subject
        item["role"] = role_name[subject]
        item["_reserved"] = False
        selected.append(item)
        used.add(tid)
    return selected[:max(1, top)]


def _load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def load_rotation(data_dir: Path) -> dict[str, Any]:
    obj = _load_json(Path(data_dir) / "rotation.json", {})
    if not isinstance(obj, dict):
        obj = {}
    if not isinstance(obj.get("topics"), dict):
        obj["topics"] = {}
    return obj


def plans_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "question_plans"


def plan_path(data_dir: Path, day: date) -> Path:
    return plans_dir(data_dir) / f"{day.isoformat()}.json"


def load_plan(data_dir: Path, day: date) -> dict[str, Any] | None:
    p = plan_path(Path(data_dir), day)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _variant(source: str) -> str:
    if "变式" in source:
        return "变式"
    if "新题" in source:
        return "新题"
    return "原题"


def _kind_label(item: dict[str, Any]) -> str:
    kind = str(item.get("题型", ""))
    if "单选" in kind:
        return "单选"
    if "判断" in kind:
        return "判断"
    if "论文" in kind:
        return "论文"
    if "案例" in kind or "简答" in kind:
        return "简答" if "案例" not in kind else "案例"
    return kind or "未知"


def _matches_kind(item: dict[str, Any], section: str) -> bool:
    kind = str(item.get("题型", ""))
    tid = str(item.get("考点", ""))
    if section == "single_choice":
        return "单选" in kind
    if section == "case":
        return tid.startswith("C") and ("案例" in kind or "简答" in kind)
    if section == "essay":
        return tid.startswith("P") and "论文" in kind
    return False


def _load_bank(project_root: Path) -> list[dict[str, Any]]:
    try:
        sys.path.insert(0, str(project_root / "scripts"))
        from migrate_study import parse_bank
    except Exception:
        parse_bank = None
    if parse_bank is not None:
        return parse_bank(project_root)
    bank_dir = project_root / "ai-bank"
    items: list[dict[str, Any]] = []
    for path in sorted(bank_dir.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        # 独立最小解析：只收正式 AI- 题，跳过模板示例。
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        for block in re.split(r"(?m)^###\s+", text)[1:]:
            m = re.search(r"`?(AI-[A-Z0-9]+-\d+)`?", block.splitlines()[0])
            if not m:
                continue
            def field(name: str) -> str:
                mm = re.search(rf"(?m)^-\s*{re.escape(name)}[：:]\s*(.+)$", block)
                return mm.group(1).strip() if mm else ""
            items.append({
                "id": m.group(1), "title": block.splitlines()[0].strip(),
                "方向": field("方向"), "考点": field("考点"), "题型": field("题型"),
                "来源": field("来源"), "file": path.name,
            })
    return items


def _recent_plan_ids(data_dir: Path, day: date) -> set[str]:
    ids: set[str] = set()
    folder = plans_dir(data_dir)
    if not folder.exists():
        return ids
    for path in sorted(folder.glob("*.json")):
        d = _parse_day(path.stem)
        # 当天的出题单允许重算重建；它自己的旧输出不是“历史已用”，否则每重建一次
        # 就会把上次选中的题也禁掉，题库越算越少。只避让更早的计划。
        if d is None or not (0 < (day - d).days < BANK_REUSE_DAYS):
            continue
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for slot in obj.get("slots", []) if isinstance(obj, dict) else []:
            if isinstance(slot, dict) and slot.get("item_id"):
                ids.add(str(slot["item_id"]))
    return ids


def _prior_day_counts(data_dir: Path, day: date, rotation: dict[str, Any]) -> Counter[str]:
    prev = day - timedelta(days=1)
    p = plan_path(data_dir, prev)
    counts: Counter[str] = Counter()
    if p.exists():
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            for slot in obj.get("slots", []):
                if isinstance(slot, dict) and slot.get("topic_id"):
                    counts[str(slot["topic_id"])] += 1
            return counts
        except Exception:
            pass
    for entry in rotation.get("topics", {}).values():
        if not isinstance(entry, dict):
            continue
        for row in entry.get("recent", []):
            if isinstance(row, dict) and row.get("date") == prev.isoformat() and row.get("item_id") is not None:
                tid = row.get("topic_id")
                if tid:
                    counts[str(tid)] += 1
    return counts


class _Rotator:
    """在内存中预演轮换；commit 时才写回最近三条旋转记录。"""

    def __init__(self, data_dir: Path, day: date, rotation: dict[str, Any], bank: list[dict[str, Any]]):
        self.data_dir = data_dir
        self.day = day
        self.rotation = copy.deepcopy(rotation)
        topics = self.rotation.setdefault("topics", {})
        self.original: dict[str, list[dict[str, Any]]] = {}
        for tid, entry in topics.items():
            if not isinstance(entry, dict):
                self.original[tid] = []
                continue
            rows = entry.get("recent", []) if isinstance(entry, dict) else []
            # 同一天重复生成出题单时，从当天首次生成前的快照重算，而不是把上次
            # 预演结果当成历史；否则每重建一次方向/下一方向就会再转一格。
            baseline = entry.get("day_baseline")
            if entry.get("updated_for") == day.isoformat() and isinstance(baseline, dict) and isinstance(baseline.get("recent"), list):
                rows = baseline["recent"]
            kept = []
            for row in rows:
                d = _parse_day(row.get("date")) if isinstance(row, dict) else None
                if d is not None and d < day:
                    kept.append(dict(row))
            self.original[tid] = kept
        self.next_direction: dict[str, str] = {}
        for tid, entry in topics.items():
            if not isinstance(entry, dict):
                continue
            baseline = entry.get("day_baseline")
            if entry.get("updated_for") == day.isoformat() and isinstance(baseline, dict):
                prior_next = baseline.get("next_direction")
            else:
                prior_next = entry.get("next_direction")
            if prior_next:
                self.next_direction[tid] = str(prior_next)
        self.planned: list[dict[str, Any]] = []
        self.bank = bank
        self.directions: dict[str, list[str]] = OrderedDict()
        for item in bank:
            tid, direction = str(item.get("考点", "")), str(item.get("方向", ""))
            if tid and direction:
                lst = self.directions.setdefault(tid, [])
                if direction not in lst:
                    lst.append(direction)
        self.forbidden_ids = _recent_plan_ids(data_dir, day)
        for tid, rows in self.original.items():
            for row in rows:
                d = _parse_day(row.get("date"))
                if d is not None and 0 <= (day - d).days < BANK_REUSE_DAYS and row.get("item_id"):
                    self.forbidden_ids.add(str(row["item_id"]))

    def _planned(self, tid: str) -> list[dict[str, Any]]:
        return [r for r in self.planned if r["topic_id"] == tid]

    def recent_dirs(self, tid: str) -> list[str]:
        # planned 都是当日、按先后追加；最近的排在前面，否则同日第 3 个槽位看不到刚用过的第 3 个方向。
        rows = list(reversed(self._planned(tid))) + sorted(
            self.original.get(tid, []), key=lambda r: str(r.get("date", "")), reverse=True)
        return [str(r.get("direction", "")) for r in rows[:2] if r.get("direction")]

    def used_today(self, tid: str) -> set[str]:
        return {str(r["direction"]) for r in self._planned(tid) if r.get("date") == self.day.isoformat()}

    def _record(self, tid: str, direction: str, section: str, item: dict[str, Any] | None) -> None:
        self.planned.append({
            "topic_id": tid,
            "date": self.day.isoformat(),
            "direction": direction,
            "type": SECTION_INFO[section][1],
            "variant": _variant(str((item or {}).get("来源", ""))) if item else "新题",
            "item_id": (item or {}).get("id"),
        })

    def gap_direction(self, tid: str, section: str) -> tuple[str, dict[str, bool]]:
        allowed = list(self.directions.get(tid) or GENERIC_DIRECTIONS[section])
        nxt = self.next_direction.get(tid)
        if nxt in allowed:
            idx = allowed.index(nxt)
            allowed = allowed[idx:] + allowed[:idx]
        recent = self.recent_dirs(tid)
        used = self.used_today(tid)
        scored = []
        for idx, direction in enumerate(allowed):
            blocked = direction in recent
            same_day = direction in used
            scored.append(((blocked, same_day, idx), direction, blocked, same_day))
        _, direction, blocked, same_day = min(scored, key=lambda x: x[0])
        # 当日已出过的方向即使已滑出“最近 2 次”，仍是复用，必须显式标记。
        return direction, {"direction_reuse": blocked or same_day, "same_direction_today": same_day}

    def pick_item(self, tid: str, section: str) -> tuple[dict[str, Any] | None, str, dict[str, bool]]:
        candidates = [i for i in self.bank if str(i.get("考点", "")) == tid and _matches_kind(i, section)]
        candidates = [i for i in candidates if str(i.get("id")) not in self.forbidden_ids]
        if not candidates:
            direction, flags = self.gap_direction(tid, section)
            return None, direction, flags
        recent = self.recent_dirs(tid)
        used = self.used_today(tid)
        ranked = []
        for idx, item in enumerate(candidates):
            direction = str(item.get("方向", ""))
            blocked = direction in recent
            same_day = direction in used
            ranked.append(((blocked, same_day, idx), item, direction, blocked, same_day))
        _, item, direction, blocked, same_day = min(ranked, key=lambda x: x[0])
        self.forbidden_ids.add(str(item["id"]))
        return item, direction, {"direction_reuse": blocked or same_day, "same_direction_today": same_day}

    def record(self, tid: str, direction: str, section: str, item: dict[str, Any] | None) -> None:
        self._record(tid, direction, section, item)

    def commit(self) -> dict[str, Any]:
        topics = self.rotation.setdefault("topics", {})
        touched = sorted({r["topic_id"] for r in self.planned})
        for tid in touched:
            rows = [dict(r) for r in reversed(self._planned(tid))]
            rows += sorted(self.original.get(tid, []), key=lambda r: str(r.get("date", "")), reverse=True)
            rows = rows[:3]
            entry = topics.get(tid) if isinstance(topics.get(tid), dict) else {}
            if entry.get("updated_for") != self.day.isoformat() or not isinstance(entry.get("day_baseline"), dict):
                # 当天首算时冻结基线；它只在同日重建时用于复原，不参与历史题目避让。
                entry["day_baseline"] = {
                    "recent": [dict(r) for r in self.original.get(tid, [])],
                    "next_direction": entry.get("next_direction"),
                }
            entry["recent"] = rows
            allowed = self.directions.get(tid)
            if allowed:
                last = self._planned(tid)[-1]["direction"]
                if last in allowed:
                    entry["next_direction"] = allowed[(allowed.index(last) + 1) % len(allowed)]
            entry["updated_for"] = self.day.isoformat()
            topics[tid] = entry
        return self.rotation


def _summarize_topics(state: dict[str, Any], payload: dict[str, Any], day: date) -> dict[str, dict[str, Any]]:
    rec_rank: dict[str, int] = {}
    for idx, rec in enumerate((payload.get("recommendations") or payload.get("recommended") or []) if isinstance(payload, dict) else []):
        if isinstance(rec, dict) and (rec.get("topic_id") or rec.get("id")):
            rec_rank[str(rec.get("topic_id") or rec.get("id"))] = idx
    out: dict[str, dict[str, Any]] = {}
    for tid, rec in (state.get("topics") or {}).items():
        if not isinstance(rec, dict):
            continue
        mastery = rec.get("mastery") if isinstance(rec.get("mastery"), dict) else {}
        attempts = sum(int(m.get("attempt_count", 0) or 0) for m in mastery.values() if isinstance(m, dict))
        due_dates = []
        for m in mastery.values():
            if isinstance(m, dict):
                d = _parse_day(m.get("next_review_at"))
                if d is not None:
                    due_dates.append(d)
        overdue = max(((day - d).days for d in due_dates), default=None)
        wrong = sum(int(v or 0) for v in (rec.get("wrong_reason_counts") or {}).values())
        if not wrong:
            wrong = sum(sum(int(v or 0) for v in (m.get("wrong_reason_counts") or {}).values())
                        for m in mastery.values() if isinstance(m, dict))
        out[str(tid)] = {
            "topic_id": str(tid), "name": str(rec.get("name") or tid), "subject": subject_of(str(tid)),
            "attempts": attempts, "wrong": wrong, "overdue": overdue, "due": overdue is not None and overdue >= 0,
            "rec_rank": rec_rank.get(str(tid), 10_000),
        }
    return out


def _allocate_slots(state_summary: dict[str, dict[str, Any]], picks: list[dict[str, Any]],
                    prior_counts: Counter[str], ranked: list[str], warnings: list[str],
                    reserved: dict[str, int] | None = None) -> list[dict[str, Any]]:
    assigned_today: Counter[str] = Counter()
    allocations: list[dict[str, Any]] = []
    reserved = reserved or {}

    def capacity(tid: str) -> int:
        two_day_room = MAX_TWO_DAYS - int(prior_counts.get(tid, 0)) - int(assigned_today.get(tid, 0)) - int(reserved.get(tid, 0))
        one_day_room = MAX_ONE_DAY - int(assigned_today.get(tid, 0)) - int(reserved.get(tid, 0))
        return max(0, min(one_day_room, two_day_room))

    ids = [t["topic_id"] for t in picks if t.get("subject") != "essay"]
    if len(ids) < 2:
        for tid in ranked:
            if tid not in ids and state_summary[tid]["subject"] != "essay":
                ids.append(tid)
            if len(ids) >= 2:
                break
    today_cands = ids[:2]
    due_cands = [t["topic_id"] for t in sorted(state_summary.values(),
                 key=lambda x: (-int(x["overdue"] or -10**6), -x["wrong"], x["rec_rank"], x["topic_id"]))
                 if t["due"] and int(t["overdue"] or 0) <= 3 and t["subject"] != "essay"]
    wrong_cands = [t["topic_id"] for t in sorted(state_summary.values(),
                   key=lambda x: (-x["wrong"], x["rec_rank"], x["topic_id"])) if t["wrong"] > 0 and t["subject"] != "essay"]
    overdue_cands = [t["topic_id"] for t in sorted(state_summary.values(), key=lambda x: (
        0 if (x["overdue"] is not None and x["overdue"] > 3) else 1,
        0 if x["attempts"] == 0 and x["overdue"] is None else 1,
        -(int(x["overdue"]) if x["overdue"] is not None and x["overdue"] > 0 else 0),
        x["rec_rank"], x["topic_id"])) if (t["subject"] != "essay" and
         ((t["overdue"] is not None and t["overdue"] > 3) or t["attempts"] == 0))]
    pools = {
        "today_points": today_cands, "due_review": due_cands,
        "wrong_retrain": wrong_cands, "overdue_or_untouched": overdue_cands,
    }
    for pool, (quota, label) in QUOTAS.items():
        cands = pools[pool]
        if not cands:
            warnings.append(f"{label} 暂无符合条件的考点，配额改由其他考点补足")
        eligible = list(cands)
        got = 0
        while got < quota:
            avail = [tid for tid in eligible if capacity(tid) > 0]
            is_fallback = False
            if not avail:
                avail = [tid for tid in ranked if capacity(tid) > 0]
                is_fallback = True
            if not avail:
                # 极端小档案也不丢槽位，但显式报容量溢出。
                avail = eligible or ranked
                warnings.append(f"{label} 配额 {got + 1}/{quota} 受日均/两日上限约束，标记为 capacity_overflow")
                tid = avail[got % len(avail)]
                allocations.append({"quota": pool, "topic_id": tid, "eligible": tid in cands,
                                    "fallback": True, "capacity_overflow": True})
            else:
                tid = avail[got % len(avail)]
                allocations.append({"quota": pool, "topic_id": tid, "eligible": tid in cands,
                                    "fallback": is_fallback, "capacity_overflow": False})
                if is_fallback:
                    warnings.append(f"{label} 的合格考点已达上限，第 {got + 1} 题由 {tid} 补足")
            assigned_today[tid] += 1
            got += 1
    return allocations


def _strip_answer(text: str) -> str:
    m = re.search(r"题干[：:]\s*(.*?)(?=\n\s*-\s*(?:答案|解析|评分要点)[：:])", text, flags=re.S)
    if m:
        return m.group(1).strip()
    return ""


def build_plan(data_dir: Path | str, day: date | None = None, *, project_root: Path | str | None = None,
               commit: bool = False, payload: dict[str, Any] | None = None, top: int = 3,
               essay_day: bool = False) -> dict[str, Any]:
    data_dir = Path(data_dir)
    project_root = Path(project_root) if project_root else ROOT
    day = day or date.today()
    state = _load_json(data_dir / "state.json", {})
    if not isinstance(state, dict) or not isinstance(state.get("topics"), dict):
        raise RuntimeError(f"无法读取学习状态：{data_dir / 'state.json'}")
    if payload is None:
        cmd = [sys.executable, str(project_root / "scripts" / "tutor.py"), "--data-dir", str(data_dir),
               "recommend", "--json", "--today", day.isoformat(), "--limit", "100"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        raw = proc.stdout.strip()
        start = raw.find("{")
        if proc.returncode != 0 or start < 0:
            raise RuntimeError(f"recommend 调用失败（exit {proc.returncode}）：{proc.stderr.strip() or raw[:200]}")
        try:
            payload = json.loads(raw[start:])
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"recommend 未返回合法 JSON：{exc}") from exc
    picks = select_teaching(payload, essay_day=essay_day, top=top)
    warnings: list[str] = []
    rotation = load_rotation(data_dir)
    bank = _load_bank(project_root)
    rot = _Rotator(data_dir, day, rotation, bank)
    summary = _summarize_topics(state, payload, day)
    if not summary:
        raise RuntimeError("学习状态中没有考点，无法排出题单")
    ranked = [t["topic_id"] for t in sorted(summary.values(), key=lambda x: (
        -int(x["overdue"] if x["overdue"] is not None and x["overdue"] > 0 else 0),
        -int(x["overdue"] is not None and x["overdue"] > 3), x["rec_rank"], x["topic_id"]))]
    prior = _prior_day_counts(data_dir, day, rotation)
    case_tid = next((tid for tid in summary if tid.startswith("C")), None) or next(
        (t["topic_id"] for t in picks if t.get("subject") == "case"), ranked[0])
    allocations = _allocate_slots(summary, picks, prior, ranked, warnings, reserved={case_tid: CASE_TOTAL})
    if len(picks) < 3:
        warnings.append(f"今日教案仅选到 {len(picks)} 个教学角色；可用 --top 3 补齐三元组")
    for name, value in prior.items():
        if value > MAX_ONE_DAY:
            warnings.append(f"前一日 {name} 已排 {value} 题，超过单日上限，请核对历史出题单/账本")

    slots: list[dict[str, Any]] = []
    serial = 0
    for alloc in allocations:
        serial += 1
        tid = alloc["topic_id"]
        item, direction, flags = rot.pick_item(tid, "single_choice")
        rot.record(tid, direction, "single_choice", item)
        slot = {
            "slot_id": f"S{serial:02d}", "section": "single_choice", "question_type": "单选",
            "quota": alloc["quota"], "quota_label": QUOTAS[alloc["quota"]][1], "topic_id": tid,
            "topic_name": summary[tid]["name"], "direction": direction,
            "origin": "ai-bank" if item else "to_generate",
            "status": "ready" if item else "to_generate", "item_id": item.get("id") if item else None,
            "title": str(item.get("title") or f"{summary[tid]['name']}·{direction}") if item else f"{summary[tid]['name']}·{direction}",
            "source": item.get("来源") if item else None,
            "fallback": alloc["fallback"], "capacity_overflow": alloc["capacity_overflow"],
        }
        if item:
            slot["stem"] = _strip_answer(str(item.get("raw", "")))
        else:
            slot["instruction"] = "出一道四选一单选；必须换新情境或新干扰项，答案与解析只进私有答案区，不写进题面。"
        slot.update(flags)
        slots.append(slot)

    related = [t["topic_id"] for t in picks if t.get("subject") != "essay" and t["topic_id"] != case_tid]
    for tid in ranked:
        if tid != case_tid and tid not in related and summary[tid]["subject"] == "comprehensive":
            related.append(tid)
        if len(related) >= 2:
            break
    knowledge_points = [case_tid] + related[:2]
    for ordinal in range(1, CASE_TOTAL + 1):
        serial += 1
        item, direction, flags = rot.pick_item(case_tid, "case")
        rot.record(case_tid, direction, "case", item)
        slot = {
            "slot_id": f"S{serial:02d}", "section": "case", "question_type": "案例",
            "quota": None, "quota_label": "案例必做", "topic_id": case_tid,
            "topic_name": summary.get(case_tid, {}).get("name", case_tid), "direction": direction,
            "origin": "ai-bank" if item else "to_generate", "status": "ready" if item else "to_generate",
            "item_id": item.get("id") if item else None,
            "title": str(item.get("title")) if item else f"案例 {ordinal}·{direction}",
            "source": item.get("来源") if item else None,
            "knowledge_points": knowledge_points, "max_questions": 2,
            "requirements": {"knowledge_points": "2–3 个，至少跨两个维度或两个考点", "sub_questions": "≤2 问",
                             "rotation": "中等规模真实场景，分卷轮换；给背景、约束与故障现象，不预设答案"},
        }
        if item:
            slot["stem"] = _strip_answer(str(item.get("raw", "")))
        else:
            slot["instruction"] = "按本槽位知识点与方向出一道案例；≤2 问，含可量化评分点，答案不写进题面。"
        slot.update(flags)
        slots.append(slot)

    essay_tid = next((t["topic_id"] for t in picks if t.get("subject") == "essay"), None) or next(
        (tid for tid in summary if tid.startswith("P")), ranked[0])
    serial += 1
    item, direction, flags = rot.pick_item(essay_tid, "essay")
    rot.record(essay_tid, direction, "essay", item)
    slot = {
        "slot_id": f"S{serial:02d}", "section": "essay", "question_type": "论文段",
        "quota": None, "quota_label": "论文段", "topic_id": essay_tid,
        "topic_name": summary.get(essay_tid, {}).get("name", essay_tid), "direction": direction,
        "origin": "ai-bank" if item else "to_generate", "status": "ready" if item else "to_generate",
        "item_id": item.get("id") if item else None,
        "title": str(item.get("title")) if item else f"论文段·{direction}",
        "source": item.get("来源") if item else None,
        "word_range": [150, 250],
        "requirements": {"word_range": "150–250 字（超 20% 降档）", "cadence": "每 1–2 周安排一次完整论文提纲或整篇练习；论文段不可当作完整论文已练过"},
    }
    if item:
        slot["stem"] = _strip_answer(str(item.get("raw", "")))
    else:
        slot["instruction"] = "围绕当日论文方向写 150–250 字论证段：亮明论点、给项目依据、讲清取舍与量化结果。"
    slot.update(flags)
    slots.append(slot)

    by_section: dict[str, dict[str, Any]] = {}
    for section in SECTION_INFO:
        rows = [s for s in slots if s["section"] == section]
        by_section[section] = {
            "label": SECTION_INFO[section][0], "total": len(rows),
            "ready": sum(1 for r in rows if r["status"] == "ready"),
            "to_generate": sum(1 for r in rows if r["status"] == "to_generate"),
            "by_quota": dict(Counter(r["quota"] for r in rows if r.get("quota"))),
        }
    gaps = [{"slot_id": s["slot_id"], "section": s["section"], "quota": s.get("quota"),
             "topic_id": s["topic_id"], "direction": s["direction"], "question_type": s["question_type"]}
            for s in slots if s["status"] == "to_generate"]
    plan = {
        "schema_version": 1, "date": day.isoformat(), "essay_day": bool(essay_day), "top": top,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "teaching": [{"topic_id": t["topic_id"], "role": t.get("role"), "subject": t.get("subject"),
                      "name": t.get("name") or t.get("title") or t["topic_id"]} for t in picks],
        "total_slots": len(slots), "sections": by_section, "slots": slots, "gaps": gaps,
        "gaps_total": len(gaps), "warnings": warnings,
        "rotation_touched": sorted({s["topic_id"] for s in slots}),
        "next_review_plan": {"yesterday_counts": dict(prior), "limits": {"one_day_per_topic": MAX_ONE_DAY,
                                                                         "two_days_per_topic": MAX_TWO_DAYS}},
    }
    if commit:
        new_rotation = rot.commit()
        _atomic_write(plan_path(data_dir, day), json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
        _atomic_write(data_dir / "rotation.json", json.dumps(new_rotation, ensure_ascii=False, indent=2) + "\n")
    return plan


def render_text(plan: dict[str, Any]) -> str:
    lines = [f"# {plan['date']} 出题单（{plan['total_slots']} 槽位）", ""]
    for key, info in plan["sections"].items():
        lines.append(f"- {info['label']} {info['total']}：已有 AI 题 {info['ready']}，待补题 {info['to_generate']}")
    lines.append(f"- 题库缺口（诚实待命题）：{plan['gaps_total']} 题；绝不拿判断题或模板示例充数。")
    lines += ["", "## 配额分配", ""]
    for key, (quota, label) in QUOTAS.items():
        got = sum(1 for s in plan["slots"] if s.get("quota") == key)
        lines.append(f"- {label}：{got}/{quota}")
    lines += ["", "## 槽位", ""]
    for s in plan["slots"]:
        tag = "已有AI题" if s["origin"] == "ai-bank" else "待命题"
        extra = f" [{s['item_id']}]" if s.get("item_id") else ""
        reuse = "（方向轮换资源不足，复用方向）" if s.get("direction_reuse") else ""
        lines.append(f"{s['slot_id']} {s['question_type']}｜{s['topic_name']}｜{s['direction']}｜{tag}{extra}{reuse}")
        if s.get("stem"):
            lines.append("    " + s["stem"].replace("\n", " ")[:140])
    if plan["warnings"]:
        lines += ["", "## 提醒"] + [f"- {w}" for w in plan["warnings"]]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="每日出题单：30单选+2案例+1论文段，带配额与方向轮换")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD，默认今天")
    parser.add_argument("--data-dir", default=str(ROOT / ".study"))
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--write", action="store_true", help="写入私有出题单并更新 rotation.json")
    parser.add_argument("--top", type=int, default=3, help="教学角色数，默认3（综合/案例/论文各一）")
    parser.add_argument("--essay", action="store_true", help="论文日教学顺序偏重论文")
    args = parser.parse_args(argv)
    try:
        day = date.fromisoformat(args.date) if args.date else date.today()
        plan = build_plan(Path(args.data_dir), day, commit=args.write, top=args.top, essay_day=args.essay)
    except Exception as exc:
        print(f"出题单生成失败：{exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print(render_text(plan), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
