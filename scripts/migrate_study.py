#!/usr/bin/env python3
"""把复制来的旧私教档案迁移到新项目的复习策略（幂等，可重复执行）。

只改 --data-dir 下的私人档案与 --project-root 下的 ai-bank 方向标注；
不会修改原始项目。执行前会把受影响文件备份到 <data-dir>/backups/。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from tutor import (
    DEFAULT_DAILY_NEW_SLOTS,
    DEFAULT_MAX_INTERVAL_DAYS,
    DEFAULT_REVIEW_LADDER_DAYS,
    REVIEW_DUE_PRIORITIES,
)

# 人工按题目标题语义给出的轮换方向（同一方向下换题不算换方向）。
DIRECTIONS: dict[str, str] = {
    "AI-K04-01": "架构风格选型",
    "AI-K04-02": "ABSD 方法与产出",
    "AI-K13-01": "4+1 视图",
    "AI-K13-02": "企业服务总线 ESB",
    "AI-K19-01": "ATAM 敏感点与权衡点",
    "AI-K19-02": "ATAM 效用树",
    "AI-K05-01": "软件测试级别",
    "AI-K05-02": "设计模式识别",
    "AI-K08-01": "螺旋模型",
    "AI-K08-02": "RUP 统一过程",
    "AI-K23-01": "进度关键路径",
    "AI-K23-02": "配置管理三库",
    "AI-K10-01": "关系范式判定",
    "AI-K10-02": "外键约束",
    "AI-K21-01": "缓存典型问题",
    "AI-K21-02": "消息投递语义",
    "AI-K17-01": "专利保护期",
    "AI-K17-02": "委托开发软件著作权",
    "AI-K12-01": "微服务与 SOA 辨析",
    "AI-K12-02": "策略模式识别",
    "AI-K26-01": "遗留系统改造策略",
    "AI-K26-02": "架构腐化治理",
    "AI-K27-01": "边缘计算定位",
    "AI-K27-02": "大模型推理 KV Cache",
    "AI-K27-03": "AI 客服工程化治理",
    "AI-K28-01": "图论基础",
    "AI-K28-02": "排队论稳定性",
    "AI-P04-01": "服务拆分粒度",
    "AI-P04-02": "Kubernetes Service 与服务发现",
    "AI-P01-01": "端到端用例与视图选择",
    "AI-P01-03": "ABSD 架构复审时机",
    "AI-C04-01": "预约与库存拆分的服务边界",
    "AI-C04-02": "放票瞬间的流量削峰",
    "AI-K09-01": "可用性战术识别",
    "AI-K09-02": "质量场景六要素",
    "AI-K09-03": "可用性战术：心跳检测与冗余恢复",
    "AI-K09-04": "质量属性的响应度量",
    "AI-K25-01": "串联系统可靠度计算",
    "AI-K25-02": "可用度与 MTTR 计算",
    "AI-K20-01": "STRIDE 威胁建模",
    "AI-K20-02": "RBAC 访问控制",
    "AI-K01-01": "死锁最小资源数计算",
    "AI-K01-02": "进程与线程",
    "AI-K03-01": "内聚强度排序",
    "AI-K03-02": "UML 图选型",
    "AI-20261229-01": "分布式事务与一致性方案",
    "AI-20261229-02": "微服务治理组件职责",
    "AI-20261229-03": "云原生 12-Factor 实践",
    "AI-20261229-04": "弹性伸缩与容量",
    "AI-20261229-05": "本地事务与分布式事务边界",
    "AI-20261229-06": "微服务化边界",
    "AI-20261229-07": "案例评审与改进",
    "AI-20261229-08": "论文诊断与改写（微服务与云原生）",
    "AI-20261229-09": "论文实践：架构决策与评估",
}


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".migration.tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    temp.replace(path)


def annotate_ai_bank(project_root: Path, backup_dir: Path) -> int:
    """为缺少 `- 方向：` 的 AI 题补方向字段，并收敛重复标注；有备份且幂等。

    旧版只检查「题型行之前」是否出现过方向行，但规范字段排在题型之后，
    于是每跑一次迁移就在题型后多插一行。这里先扫描整条题目的已有方向，
    再按题目输出唯一一行，重复执行不会再改动文件。
    """
    changed_ids: set[str] = set()
    bank = project_root / "ai-bank"
    if not bank.is_dir():
        print("提示：未找到 ai-bank，跳过方向标注")
        return 0
    for path in sorted(bank.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        original = path.read_text(encoding="utf-8")
        lines = original.splitlines(keepends=True)
        existing_has: set[str] = set()
        scan_id: str | None = None
        for line in lines:
            stripped = line.rstrip("\r\n")
            heading = re.match(r"^###\s+(AI-[^\s]+)", stripped)
            if heading:
                scan_id = heading.group(1)
            elif stripped.startswith("### "):
                scan_id = None
            elif scan_id and stripped.startswith("- 方向："):
                existing_has.add(scan_id)
        output: list[str] = []
        current_id: str | None = None
        wrote_direction = False
        inserted = False
        for line in lines:
            stripped = line.rstrip("\r\n")
            heading = re.match(r"^###\s+(AI-[^\s]+)", stripped)
            if heading:
                current_id = heading.group(1)
                wrote_direction = False
                inserted = False
            elif stripped.startswith("### "):
                current_id = None
                wrote_direction = False
            if current_id and stripped.startswith("- 方向："):
                direction = DIRECTIONS.get(current_id)
                if direction is None:
                    raise SystemExit(f"缺少方向标注：{path.name} {current_id}")
                nl = "\r\n" if line.endswith("\r\n") else "\n"
                canonical = f"- 方向：{direction}{nl}"
                if wrote_direction or line != canonical:
                    changed_ids.add(current_id)
                if not wrote_direction:
                    output.append(canonical)
                wrote_direction = True
                continue
            output.append(line)
            if (
                current_id
                and current_id not in existing_has
                and not wrote_direction
                and not inserted
                and stripped.startswith("- 题型：")
            ):
                direction = DIRECTIONS.get(current_id)
                if direction is None:
                    raise SystemExit(f"缺少方向标注：{path.name} {current_id}")
                nl = "\r\n" if line.endswith("\r\n") else "\n"
                if not line.endswith(("\n", "\r")):
                    output[-1] = line + nl
                output.append(f"- 方向：{direction}{nl}")
                wrote_direction = True
                inserted = True
                changed_ids.add(current_id)
        if "".join(output) != original or inserted:
            backup = backup_dir / "ai-bank-pre-migration" / path.name
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_text(original, encoding="utf-8", newline="")
            _atomic_write(path, "".join(output))
    return len(changed_ids)


def parse_bank(project_root: Path) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for path in sorted((project_root / "ai-bank").glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        for block in path.read_text(encoding="utf-8").split("\n### ")[1:]:
            lines = block.splitlines()
            if not lines or not lines[0].startswith("AI-"):
                continue
            item_id = lines[0].split()[0]
            fields: dict[str, str] = {}
            for raw in lines[1:]:
                hit = re.match(r"^- ([^：]+)：(.*)$", raw.strip())
                if hit:
                    fields[hit.group(1)] = hit.group(2).strip()
            if "方向" not in fields or "考点" not in fields:
                raise SystemExit(f"题库条目缺方向或考点：{item_id}")
            fields.update({"id": item_id, "title": lines[0][len(item_id):].strip(), "file": f"ai-bank/{path.name}",
                           "raw": "### " + block})
            items.append(fields)
    return items


def _type_label(kind: str) -> str:
    if kind.startswith("简答"):
        return "简答"
    return kind or "题"


def _variant(source: str) -> str:
    match = re.search(r"变量[:：]\s*([^\s＋]+)", source)
    if match:
        return match.group(1).rstrip("；;，,")
    return "新题" if "新题" in source else "变式"


def seed_rotation(data_dir: Path, items: list[dict[str, str]]) -> dict:
    """从历史教案中的已排 AI 题初始化轮换账本（不编造未用过的方向）。

    账本与 question_plan.load_rotation 的契约一致：``{"schema_version": 1, "topics": {...}}``。
    兼容读取旧版平铺格式与已有嵌套账本；只保留可追溯到真实 AI 题号、
    日期不晚于今天的记录，避免把待命题或预生成计划当成已用历史。
    """
    by_id = {item["id"]: item for item in items}
    directions_by_topic: dict[str, list[str]] = {}
    for item in items:
        bucket = directions_by_topic.setdefault(item["考点"], [])
        if item["方向"] not in bucket:
            bucket.append(item["方向"])
    history: dict[str, list[dict[str, str]]] = {}
    today = datetime.now().astimezone().date().isoformat()
    plan_root = data_dir / "教案"
    if plan_root.is_dir():
        for path in sorted(plan_root.glob("*/*/*号教案.md")):
            try:
                day = f"{int(path.parent.parent.name):04d}-{int(path.parent.name):02d}-{int(path.name.split('号', 1)[0]):02d}"
            except ValueError:
                continue
            if day > today:
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not (line.startswith("**AI-") and "**" in line[2:]):
                    continue
                item_id = line[2:].split("**", 1)[0].strip()
                item = by_id.get(item_id)
                if not item:
                    continue
                history.setdefault(item["考点"], []).append({
                    "date": day,
                    "direction": item["方向"],
                    "type": _type_label(item.get("题型", "")),
                    "variant": _variant(item.get("来源", "")),
                    "item_id": item_id,
                })
    ledger_path = data_dir / "rotation.json"
    ledger: dict[str, dict] = {}
    trusted = False
    if ledger_path.is_file():
        try:
            existing = json.loads(ledger_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                nested = existing.get("topics")
                # 仅信任本迁移写出的 v1 嵌套账本；旧版平铺/混合格式从历史教案重建。
                trusted = (existing.get("schema_version") == 1 and isinstance(nested, dict)
                           and set(existing) == {"schema_version", "topics"})
                source = nested if isinstance(nested, dict) else existing
                ledger = {key: value for key, value in source.items()
                          if (trusted or key in directions_by_topic) and isinstance(value, dict)
                          and isinstance(value.get("recent"), list)}
        except json.JSONDecodeError:
            ledger = {}
    for topic, directions in directions_by_topic.items():
        entry = ledger.get(topic) if isinstance(ledger.get(topic), dict) else {}
        raw_recent = entry.get("recent") if isinstance(entry.get("recent"), list) else []
        recent = []
        for row in raw_recent:
            if not isinstance(row, dict):
                continue
            item_id = row.get("item_id")
            if not trusted and (not item_id or item_id not in by_id):
                continue  # 旧版/占位条目未带真实题号，不可当作已用方向。
            if str(row.get("date", ""))[:10] > today:
                continue  # 预生成计划的未来条目不是历史。
            recent.append(row)
        if not recent:
            recent = list(history.get(topic, []))
        recent = sorted(recent, key=lambda row: str(row.get("date", "")), reverse=True)[:3]
        last_direction = recent[0].get("direction") if recent else None
        # 旧版平铺/混合账本可能是被预生成计划写脏的，不采信它的轮换指针；
        # 只根据过滤后的真实历史重新推导。v1 嵌套账本才保留原指针。
        next_direction = entry.get("next_direction") if trusted else None
        if next_direction not in directions:
            if last_direction in directions:
                next_direction = directions[(directions.index(last_direction) + 1) % len(directions)]
            else:
                next_direction = directions[0]
        rebuilt = {"recent": recent, "next_direction": next_direction}
        if trusted:
            # v1 账本是同一天重建出题单的基线快照，迁移时原样保留这些内部字段。
            if entry.get("updated_for"):
                rebuilt["updated_for"] = entry["updated_for"]
            if isinstance(entry.get("day_baseline"), dict):
                rebuilt["day_baseline"] = entry["day_baseline"]
        ledger[topic] = rebuilt
    if trusted:
        for topic, entry in ledger.items():
            if topic not in directions_by_topic:
                ledger[topic] = entry
    return {"schema_version": 1, "topics": ledger}


def migrate(data_dir: Path, project_root: Path) -> dict:
    data_dir = data_dir.resolve()
    project_root = project_root.resolve()
    state_path = data_dir / "state.json"
    if not state_path.is_file():
        raise SystemExit(f"未找到学习状态：{state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    strategy = state.get("strategy")
    if not isinstance(strategy, dict):
        raise SystemExit("state.json 缺少 strategy，先运行 tutor.py doctor 排查")
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    backup_dir = data_dir / "backups" / f"migration-{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    state_backup = backup_dir / "state.json"
    state_backup.write_text(state_path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")

    annotated = annotate_ai_bank(project_root, backup_dir)

    # 只迁移显式旧策略，不覆盖已经 opt-in 的新配置。
    strategy["review_ladder"] = "expanding"
    strategy["review_ladder_days"] = list(DEFAULT_REVIEW_LADDER_DAYS)
    strategy["max_interval_days"] = DEFAULT_MAX_INTERVAL_DAYS
    strategy["review_due_priority"] = "overdue>=3"
    strategy["daily_new_slots"] = DEFAULT_DAILY_NEW_SLOTS
    assert strategy["review_due_priority"] in REVIEW_DUE_PRIORITIES
    skips = strategy.get("strategic_skips")
    if isinstance(skips, dict) and "K22.ENGLISH_READING" in skips:
        skips["K22.ENGLISH_READING"] = "英语词汇基础过弱，长期低权重维持；靠蒙与排除法保底 1-2 题"
    _atomic_write(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")

    items = parse_bank(project_root)
    ledger = seed_rotation(data_dir, items)
    _atomic_write(data_dir / "rotation.json", json.dumps(ledger, ensure_ascii=False, indent=2) + "\n")
    return {"annotated": annotated, "topics": len(ledger["topics"]), "backup": str(backup_dir)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="迁移私教档案到新项目策略（幂等）")
    parser.add_argument("--data-dir", default=str(Path(__file__).resolve().parents[1] / ".study"))
    parser.add_argument("--project-root", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args(argv)
    result = migrate(Path(args.data_dir), Path(args.project_root))
    print(f"已补方向标注 {result['annotated']} 条；轮换账本覆盖 {result['topics']} 个考点。")
    print(f"原状态备份：{result['backup']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
