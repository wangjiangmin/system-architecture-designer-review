#!/usr/bin/env python3
"""生成当日教案（先教后测）并打印开场卡、校验材料。

用法：
    python scripts/lesson_plan.py build --date 2026-12-18
    python scripts/lesson_plan.py open  --date 2026-12-18
    python scripts/lesson_plan.py check --date 2026-12-18

设计口径（以教学提效为纲）：
- 教学是自由学习，建议 60–120 分钟、默认 90，不计入应试预算；
- 应试预算每天固定 95 分钟：巩固 10 + 正式测验 70 + 判分反馈 15；不跟随档案 daily_minutes 缩水；
- 每日硬上限 180 分钟，应试之外最多 85 分钟可用于整篇论文/额外训练；
- 正式测验蓝图由 question_plan.py 排定 30 单选 + 2 案例 + 1 论文段，题库不足如实列待命题缺口；
- 在线材料只从 tutor/resource-index.json 取，缺失写「待补」，不编 URL；答案绝不进教案。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import question_plan as qplan  # noqa: E402

TUTOR_SCRIPT = REPO_ROOT / "scripts" / "tutor.py"
RESOURCE_INDEX = REPO_ROOT / "tutor" / "resource-index.json"

TEACHING_MIN = 60
TEACHING_DEFAULT = 90
TEACHING_MAX = 120
CONSOLIDATION_MINUTES = 10
QUIZ_MINUTES = 70
FEEDBACK_MINUTES = 15
FORMAL_BUDGET = CONSOLIDATION_MINUTES + QUIZ_MINUTES + FEEDBACK_MINUTES
DAILY_CAP = 180
OPTIONAL_PAPER_MINUTES = 75
SKILL_LABEL = {"recognition": "综合识别", "application": "案例应用", "production": "论文产出"}


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _recommend(data_dir: Path, day: date | None = None) -> dict[str, Any]:
    target = (day or date.today()).isoformat()
    proc = subprocess.run(
        [sys.executable, str(TUTOR_SCRIPT), "--data-dir", str(data_dir), "recommend", "--json",
         "--today", target, "--limit", "100"],
        cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"tutor.py recommend 失败：{proc.stderr.strip()[:400]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"tutor.py recommend 未返回合法 JSON：{exc}") from exc


def _resources_for(topic_id: str, index: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in index.get("resources", []) if topic_id in item.get("topics", [])]


def _plan_path(data_dir: Path, day: date) -> Path:
    return Path(data_dir) / "教案" / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day}号教案.md"


def _pick(payload: dict[str, Any], essay_day: bool, top: int) -> list[dict[str, Any]]:
    return qplan.select_teaching(payload, essay_day=essay_day, top=top)


def _budget(payload: dict[str, Any] | None, essay_day: bool = False) -> int:
    """应试预算固定 95；教学自由时段另计，不读取 profile.daily_minutes。"""
    return FORMAL_BUDGET


def _teaching_minutes(top: int) -> tuple[int, int]:
    """返回（建议总投入，每点建议分钟）；默认三点各约30，总投入可落在60–120。"""
    per = max(15, min(30, TEACHING_DEFAULT // max(1, top)))
    return max(TEACHING_MIN, min(TEACHING_MAX, per * max(1, top))), per


def _render(day: date, payload: dict[str, Any], plan: dict[str, Any], index: dict[str, Any], essay_day: bool) -> str:
    picks = plan.get("teaching", [])
    rec_by_id = {str(r.get("topic_id")): r for r in payload.get("recommendations", []) if isinstance(r, dict)}
    top = len(picks) or 1
    teach_total, per_point = _teaching_minutes(top)
    lines: list[str] = [f"# {day.isoformat()} 教案 · 先教后测", ""]
    lines += ["## 一、今日定位", ""]
    target = payload.get("target_subject", "")
    maintenance = payload.get("maintenance_subject", "")
    days_left = payload.get("days_to_exam")
    lines.append(f"- 考试倒计时：{days_left} 天；今日主攻科目：{target or '按推荐'}；科目轮换维护：{maintenance or '按推荐'}。")
    lines.append("- 今日教学角色：" + "；".join(f"{p.get('role')}→{p.get('name')}" for p in picks) + "。")
    lines.append("- 正式测验蓝图：30 道单选 + 2 道案例 + 1 段论文（150–250 字）；论文段不等于整篇论文已练。")
    lines.append("")
    lines += ["## 二、教学时段（自由学习）", ""]
    lines.append(f"> 建议投入约 {teach_total} 分钟（范围 {TEACHING_MIN}–{TEACHING_MAX}，默认 {TEACHING_DEFAULT}；今日 {top} 个点，每点先学约 {per_point} 分钟）。**自由学习，不计入 {FORMAL_BUDGET} 分钟应试预算，也不要求一次看完所有链接。**")
    lines.append("")
    for idx, pick in enumerate(picks, 1):
        tid = str(pick.get("topic_id"))
        rec = rec_by_id.get(tid, {})
        lines.append(f"### {idx}. {pick.get('role') or ''}｜{pick.get('name') or rec.get('name') or tid}")
        lines.append(f"- 考点：`{tid}`；建议用时约 {per_point} 分钟。")
        resources = rec.get("resources") or []
        if resources:
            lines.append("- 必看材料（按优先级，读要点即可，不必逐字抄）：")
            for material in resources:
                lines.append(f"  - `{material}`")
        else:
            lines.append("- 必看材料：推荐结果未给出；在 `notes/`、`cheatsheets/` 按考点名检索并记下 3 个关键术语。")
        found = _resources_for(tid, index)
        if found:
            for entry in found:
                url = entry.get("url", "")
                meta = []
                if entry.get("last_verified"):
                    meta.append(f"核验 {entry['last_verified']}")
                if entry.get("how"):
                    meta.append(str(entry["how"]))
                suffix = f"（{'；'.join(meta)}）" if meta else ""
                lines.append(f"- 在线材料：[{entry.get('title', '材料')}]({url}){suffix}")
        else:
            lines.append("- 在线材料：待补（`tutor/resource-index.json` 暂无该考点条目；不得临场编造 URL）。")
        keywords = []
        for entry in found:
            keywords += [str(k) for k in (entry.get("keywords") or []) if k]
        keywords = list(dict.fromkeys(keywords))
        lines.append(f"- 建议搜索关键字：{'、'.join(keywords[:6]) if keywords else '先按考点名“' + str(pick.get('name') or tid) + '”在 notes/ 检索'}")
        lines.append("- 学习关键点：抓定义与边界 → 对照一个熟悉项目 → 说出一个反例/风险；学完用 60 秒合上材料复述。")
        lines.append("")
    lines += ["## 三、巩固抽问（备课稿，确认接住再进正式测验）", ""]
    lines.append("1. 【学完 10 分钟后，综合】不看资料：用自己的话说清今日综合考点的核心概念、适用场景和一个反例。")
    lines.append("2. 【案例】给一个业务约束（如高峰流量或故障恢复），说出你会选哪条战术/架构决策、为什么、代价是什么。")
    lines.append("3. 【论文迁移】用 3 句话把一个今日看点说成论文论证段：论点 → 项目里的具体做法 → 可验证的结果。")
    lines.append("")
    lines.append("> 抽问只口头或草稿作答，不必抄标准答案；答不顺的点回到材料重读对应段落即可。")
    lines.append("")
    lines += ["## 四、测验蓝图", ""]
    sections = plan.get("sections", {})
    lines.append(f"- 题库实数：共 {plan.get('total_slots')} 个槽位；已有 AI 题 {sum(v.get('ready', 0) for v in sections.values())} 道，**待命题 {plan.get('gaps_total', 0)} 道**。")
    lines.append("  - 单选 30：" + f"已有 AI 题 {sections.get('single_choice', {}).get('ready', 0)}，待命题 {sections.get('single_choice', {}).get('to_generate', 0)}。")
    lines.append("  - 案例 2：" + f"已有 AI 题 {sections.get('case', {}).get('ready', 0)}，待命题 {sections.get('case', {}).get('to_generate', 0)}。")
    lines.append("  - 论文段 1：" + f"已有 AI 题 {sections.get('essay', {}).get('ready', 0)}，待命题 {sections.get('essay', {}).get('to_generate', 0)}。")
    lines.append("")
    lines.append("### 4.1 单选配额（30 题）")
    lines.append("")
    lines.append("| 配额 | 目标 | 实际槽位 | 已有 AI 题 | 待命题 |")
    lines.append("|---|---:|---:|---:|---:|")
    for key, (quota, label) in qplan.QUOTAS.items():
        rows = [s for s in plan.get("slots", []) if s.get("quota") == key]
        ready = sum(1 for s in rows if s.get("status") == "ready")
        lines.append(f"| {label} | {quota} | {len(rows)} | {ready} | {len(rows) - ready} |")
    lines.append("")
    lines.append("规则：同一天同一考点不超过 6 题；连续两日同一考点不超过 10 题；案例与论文段同样占用当日该考点的名额。")
    lines.append("")
    lines.append("### 4.2 组卷槽位（方向轮换；方向相近但题面/情境不同才算新题）")
    lines.append("")
    for section in ("single_choice", "case", "essay"):
        rows = [s for s in plan.get("slots", []) if s.get("section") == section]
        lines.append(f"**{qplan.SECTION_INFO[section][0]}（{len(rows)}）**")
        lines.append("")
        for s in rows:
            quota = f"{s.get('quota_label')}｜" if s.get("quota") else ""
            reuse = "｜⚠复用最近2次方向" if s.get("direction_reuse") else ""
            if s.get("status") == "ready":
                identity = f"已有 `{s.get('item_id')}`《{s.get('title')}》"
            else:
                identity = "**待命题**"
            extra = ""
            if section == "case":
                extra = f"｜知识点 {len(s.get('knowledge_points', []))} 个（{', '.join(s.get('knowledge_points', []))}），≤{s.get('max_questions', 2)} 问"
            elif section == "essay":
                extra = "｜150–250 字，超 20% 降档"
            lines.append(f"- `{s.get('slot_id')}` {quota}{s.get('topic_name')}（`{s.get('topic_id')}`）｜方向：{s.get('direction')}｜{identity}{extra}{reuse}")
        lines.append("")
    lines.append("### 4.3 待命题清单（题库实数缺口，不拿判断题或模板充数）")
    lines.append("")
    gaps = plan.get("gaps", [])
    if gaps:
        for g in gaps:
            lines.append(f"- `{g['slot_id']}` {g['question_type']}｜{g.get('quota') or '必做'}｜`{g['topic_id']}`｜{g['direction']}")
        lines.append("")
        lines.append("> 待命题不是“已排好可用题”。正式测验前须按槽位现场补写并接入私有卷，或如实裁剪；裁剪要说明只测哪几块、缺哪几块下次补。")
    else:
        lines.append("- 无：今日蓝图全部槽位均有可用 AI 题。")
    lines.append("")
    lines += ["## 五、时间预算", ""]
    lines.append("| 环节 | 时长 | 是否计入应试预算 |")
    lines.append("|---|---:|---|")
    lines.append(f"| 教学自由学习（建议） | 约 {teach_total} 分钟（{TEACHING_MIN}–{TEACHING_MAX}，默认 {TEACHING_DEFAULT}） | 否，独立计时 |")
    lines.append(f"| 巩固抽问 | {CONSOLIDATION_MINUTES} 分钟 | 是 |")
    lines.append(f"| 正式测验 | {QUIZ_MINUTES} 分钟 | 是 |")
    lines.append(f"| 判分与反馈 | {FEEDBACK_MINUTES} 分钟 | 是 |")
    lines.append(f"| **应试预算合计** | **{FORMAL_BUDGET} 分钟** | — |")
    lines.append("")
    lines.append(f"- 每日硬上限 {DAILY_CAP} 分钟：应试 {FORMAL_BUDGET} 分钟之外，最多还有 {DAILY_CAP - FORMAL_BUDGET} 分钟可用于整篇论文或额外训练；自由教学不计入这个上限，也绝不挤占正式测验的 {QUIZ_MINUTES} 分钟。")
    lines.append(f"- 本预算固定，不随档案 `daily_minutes` 缩水；状态里的 `daily_minutes` 仅保留为历史偏好，不再是当日应试计时器。")
    if essay_day:
        lines.append(f"- 今日为论文日：如安排整篇论文练习，另从加练额度中取 {OPTIONAL_PAPER_MINUTES} 分钟（剩余 {DAILY_CAP - FORMAL_BUDGET - OPTIONAL_PAPER_MINUTES} 分钟机动）；论文段仍只是微写作，不等于整篇已练。")
    lines.append("")
    lines += ["## 六、风险备注", ""]
    risks: list[str] = []
    if plan.get("gaps_total", 0) > 0:
        risks.append(f"题库有实数缺口：{plan['gaps_total']} 道待命题（单选 {sections.get('single_choice', {}).get('to_generate', 0)}、案例 {sections.get('case', {}).get('to_generate', 0)}、论文段 {sections.get('essay', {}).get('to_generate', 0)}）。蓝图可用不等于题目备齐，须补写或如实裁剪。")
    reuse_slots = [s["slot_id"] for s in plan.get("slots", []) if s.get("direction_reuse")]
    if reuse_slots:
        risks.append(f"方向轮换资源不足：{len(reuse_slots)} 个槽位（{'、'.join(reuse_slots[:8])}{'…' if len(reuse_slots) > 8 else ''}）复用了该考点最近 2 次出现过的方向，已在 4.2 标注；补新题时优先扩展新方向，避免题面只换数字。")
    overflow = [s["slot_id"] for s in plan.get("slots", []) if s.get("capacity_overflow")]
    if overflow:
        risks.append(f"容量约束溢出：{len(overflow)} 个槽位超出单日 6 或两日 10 的考点上限（档案考点太少）；应补足档案或拆分为两天。")
    for warning in plan.get("warnings", []):
        if "补足" in warning or "暂无条件" in warning:
            risks.append("配额兑现提醒：" + warning + "。这些补位题不属于原配额口径，测后复盘要单独标记。")
    if len(picks) < 3:
        risks.append(f"今日只选到 {len(picks)} 个教学角色，未凑齐综合/案例/论文三元组；需检查推荐池。")
    for r in risks:
        lines.append(f"- {r}")
    if not risks:
        lines.append("- 结构性风险暂未发现：配额、方向与容量检查均通过；仍以实际作答证据复盘，不凭计划推断掌握。")
    lines.append("- 风险备注只记录当日真实风险，不复述历史原因，也不把警示自动当成新的排期约束。")
    lines.append("")
    return "\n".join(lines)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def cmd_build(args: argparse.Namespace) -> int:
    day = date.fromisoformat(args.date)
    data_dir = Path(args.data_dir)
    payload = _recommend(data_dir, day)
    index = _load_json(RESOURCE_INDEX) if RESOURCE_INDEX.exists() else {"resources": []}
    try:
        plan = qplan.build_plan(data_dir, day, commit=True, payload=payload, top=args.top, essay_day=args.essay)
    except Exception as exc:
        raise SystemExit(f"出题单生成失败：{exc}") from exc
    text = _render(day, payload, plan, index, args.essay)
    target = _plan_path(data_dir, day)
    _write_text(target, text)
    month_index = target.parent / "_index.json"
    entries: list[dict[str, Any]] = []
    if month_index.exists():
        try:
            entries = _load_json(month_index).get("days", [])
        except (json.JSONDecodeError, OSError):
            entries = []
    teach_total, per_point = _teaching_minutes(len(plan.get("teaching", [])) or 1)
    entries = [e for e in entries if e.get("date") != day.isoformat()]
    entries.append({
        "date": day.isoformat(), "file": target.name,
        "topics": [p.get("topic_id") for p in plan.get("teaching", [])],
        "minutes": FORMAL_BUDGET, "teaching_minutes_suggested": teach_total, "teaching_minutes_per_point": per_point,
        "optional_practice_room": DAILY_CAP - FORMAL_BUDGET,
        "slots_total": plan.get("total_slots"), "gaps_total": plan.get("gaps_total"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    entries.sort(key=lambda e: e.get("date", ""))
    _write_text(month_index, json.dumps({"schema_version": 1, "days": entries}, ensure_ascii=False, indent=2) + "\n")
    print(f"已生成教案：{target}")
    print(f"出题单：{qplan.plan_path(data_dir, day)}（{plan.get('total_slots')} 槽位，待命题 {plan.get('gaps_total')} 道）")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    day = date.fromisoformat(args.date)
    data_dir = Path(args.data_dir)
    plan = qplan.load_plan(data_dir, day)
    if plan is None:
        payload = _recommend(data_dir, day)
        plan = qplan.build_plan(data_dir, day, commit=False, payload=payload, top=args.top, essay_day=args.essay)
    else:
        payload = None
    index = _load_json(RESOURCE_INDEX) if RESOURCE_INDEX.exists() else {"resources": []}
    picks = plan.get("teaching", [])
    now = datetime.now().astimezone()
    names = "、".join(str(p.get("name", "")) for p in picks)
    keywords: list[str] = []
    for item in picks:
        for entry in _resources_for(str(item.get("topic_id", "")), index):
            keywords += [str(k) for k in (entry.get("keywords") or [entry.get("title", "")]) if k]
    teach_total, per_point = _teaching_minutes(len(picks) or 1)
    print(f"[现在 {now:%H:%M}] 开始 {names} 学习")
    print(f"（教学时段，自由学习，不计入 {FORMAL_BUDGET} 分钟应试预算；建议约 {teach_total} 分钟，每点约 {per_point} 分钟，范围 {TEACHING_MIN}–{TEACHING_MAX}）")
    deduped = list(dict.fromkeys(k for k in keywords if k))
    print(f"建议搜索关键字：{'、'.join(deduped[:6]) or '按考点名检索 notes/'}")
    print(f"教案：{_plan_path(data_dir, day)}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    day = date.fromisoformat(args.date)
    data_dir = Path(args.data_dir)
    payload = _recommend(data_dir, day)
    index = _load_json(RESOURCE_INDEX) if RESOURCE_INDEX.exists() else {"resources": []}
    picks = qplan.select_teaching(payload, essay_day=args.essay, top=args.top)
    problems: list[str] = []
    warnings: list[str] = []
    for item in picks:
        for material in item.get("resources") or []:
            rel = str(material).split(":")[0]
            if not (REPO_ROOT / rel).exists():
                problems.append(f"材料缺失：{material}")
        found = _resources_for(str(item.get("topic_id", "")), index)
        if not found:
            warnings.append(f"资源待补：{item.get('topic_id')} 在 resource-index.json 中无条目")
        for entry in found:
            if not str(entry.get("url", "")).startswith("http"):
                problems.append(f"URL 非法：{entry.get('title')}")
    plan_file = _plan_path(data_dir, day)
    if not plan_file.exists():
        problems.append(f"教案未生成：{plan_file}")
    qp_file = qplan.plan_path(data_dir, day)
    if not qp_file.exists():
        problems.append(f"出题单未生成：{qp_file}")
    else:
        try:
            qp = json.loads(qp_file.read_text(encoding="utf-8"))
            if len(qp.get("slots", [])) != qplan.TOTAL_SLOTS:
                problems.append(f"出题单槽位不是 {qplan.TOTAL_SLOTS}：{len(qp.get('slots', []))}")
            quotas = {k: sum(1 for s in qp.get("slots", []) if s.get("quota") == k) for k in qplan.QUOTAS}
            for key, (target, _) in qplan.QUOTAS.items():
                if quotas[key] != target:
                    problems.append(f"配额 {key} 实际 {quotas[key]}，目标 {target}")
            if qp.get("gaps_total", 0) > 0:
                warnings.append(f"题库实数缺口：{qp['gaps_total']} 道待命题（蓝图槽位仍完整，题目需补写或裁剪）")
        except Exception as exc:
            problems.append(f"出题单损坏：{exc}")
    if plan_file.exists():
        text = plan_file.read_text(encoding="utf-8")
        for heading in ("今日定位", "教学时段（自由学习）", "巩固抽问", "测验蓝图", "时间预算", "风险备注"):
            if heading not in text:
                problems.append(f"教案缺少章节：{heading}")
        for stale in ("当场补 2 道", "碰运气蒙 1-2 道", "靠猜与排除法"):
            if stale in text:
                problems.append(f"教案残留旧口径：{stale}")
    for warning in warnings:
        print(f"! {warning}")
    if problems:
        for problem in problems:
            print(f"- {problem}")
        return 1
    print(f"检查通过：{plan_file}")
    print(f"结构校验通过：出题单 {qplan.TOTAL_SLOTS} 槽位；待命题 {qp.get('gaps_total', 0)} 道（已如实提示，不阻断生成）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成/打开/校验当日教案（先教后测）")
    parser.add_argument("command", choices=["build", "open", "check"])
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--data-dir", default=str(REPO_ROOT / ".study"))
    parser.add_argument("--essay", action="store_true", help="论文日：教学顺序偏重论文，加练额度可安排整篇论文")
    parser.add_argument("--top", type=int, default=3, help="教学角色数，默认3（综合/案例/论文各一）")
    args = parser.parse_args(argv)
    if args.command == "build":
        return cmd_build(args)
    if args.command == "open":
        return cmd_open(args)
    return cmd_check(args)


if __name__ == "__main__":
    raise SystemExit(main())
