"""出题单、先教后测教案与周复查方向轮换的回归测试。

全部使用合成题库/状态与临时目录，不读取任何真实学员数据。
"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import lesson_plan  # noqa: E402
import question_plan as qp  # noqa: E402
import review_questions as rq  # noqa: E402
from test_tutor import _TempDirectory  # noqa: E402


DAY = date(2026, 12, 31)


def _synthetic_bank() -> list[dict]:
    """每个知识点有4个方向；只有少量真实可选题，其余方向用非单选题占位。"""
    bank: list[dict] = []
    for i in range(1, 13):
        tid = f"K{i:02d}.SYNTH"
        for idx, direction in enumerate(["方向A", "方向B", "方向C", "方向D"]):
            bank.append({"id": f"DUMMY-K{i:02d}-{idx}", "考点": tid, "方向": direction,
                         "题型": "判断", "title": "方向占位", "raw": ""})
    bank = [b for b in bank if not b["考点"].startswith("K09")]
    bank += [
        {"id": "AI-K09-01", "考点": "K09.SYNTH", "方向": "方向A", "题型": "单选题",
         "title": "综合题一", "来源": "[新题] 合成", "_order": 0},
        {"id": "DUMMY-K09-B", "考点": "K09.SYNTH", "方向": "方向B", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "DUMMY-K09-C", "考点": "K09.SYNTH", "方向": "方向C", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "DUMMY-K09-D", "考点": "K09.SYNTH", "方向": "方向D", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "DUMMY-C04-1", "考点": "C04.SYNTH", "方向": "案例方向甲", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "DUMMY-C04-2", "考点": "C04.SYNTH", "方向": "案例方向乙", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "AI-C04-01", "考点": "C04.SYNTH", "方向": "案例方向丙", "题型": "案例",
         "title": "票务改造案例", "来源": "[新题] 合成", "_order": 1},
        {"id": "DUMMY-P01-1", "考点": "P01.SYNTH", "方向": "论文方向甲", "题型": "判断", "title": "方向占位", "raw": ""},
        {"id": "AI-P01-01", "考点": "P01.SYNTH", "方向": "论文方向乙", "题型": "论文",
         "title": "低空项目论文", "来源": "[变式] 合成", "_order": 2},
    ]
    # 保持 K09 的方向顺序 A/B/C/D：先把后来插入 K09 的条目还原排序。
    non_k09 = [b for b in bank if not str(b.get("考点", "")).startswith("K09")]
    k09 = [b for b in bank if str(b.get("考点", "")).startswith("K09")]
    k09.sort(key=lambda b: {"方向A": 0, "方向B": 1, "方向C": 2, "方向D": 3}.get(b["方向"], 9))
    bank = non_k09 + k09
    for b in bank:
        if b["id"] == "AI-K09-01":
            b["raw"] = "### 综合题一\n- 题干：某系统采用新架构，以下哪项正确？\nA. 甲 B. 乙 C. 丙 D. 丁\n- 答案：SECRET-K09\n- 解析：不得外发"
        elif b["id"] == "AI-C04-01":
            b["raw"] = "### 票务改造案例\n- 题干：阅读票务平台故障背景，回答服务拆分与削峰问题。\n- 答案：SECRET-C04\n- 解析：不得外发"
        elif b["id"] == "AI-P01-01":
            b["raw"] = "### 低空项目论文\n- 题干：论述架构决策与效用评估的取舍。\n- 答案：SECRET-P01\n- 解析：不得外发"
    return bank


def _recommendations() -> dict:
    recs = []
    for tid, name, subject in [
        ("C04.SYNTH", "案例-智慧旅游", "case"), ("P01.SYNTH", "论文-架构决策", "essay"),
        ("K09.SYNTH", "综合-质量属性", "comprehensive"),
    ] + [(f"K{i:02d}.SYNTH", f"综合-考点{i}", "comprehensive") for i in range(1, 13)]:
        recs.append({"topic_id": tid, "id": tid, "name": name, "subject": subject,
                     "keywords": ["合成关键词"], "estimated_minutes": 20,
                     "resources": ["notes/synthetic.md"]})
    return {"recommendations": recs}


def _synthetic_state() -> dict:
    topics = {}
    for i in range(1, 13):
        tid = f"K{i:02d}.SYNTH"
        attempts = 0 if i >= 7 else 30
        next_review = (DAY - timedelta(days=i % 4)).isoformat() if i <= 8 else None
        topics[tid] = {
            "name": f"综合-考点{i}",
            "mastery": {"single": {"attempt_count": attempts, "next_review_at": next_review}},
            "wrong_reason_counts": {"概念混淆": 9 - i} if i <= 6 else {},
        }
    topics["C04.SYNTH"] = {"name": "案例-智慧旅游", "mastery": {"single": {"attempt_count": 15}},
                           "wrong_reason_counts": {"概念混淆": 2}}
    topics["P01.SYNTH"] = {"name": "论文-架构决策", "mastery": {"single": {"attempt_count": 2}},
                           "wrong_reason_counts": {}}
    return {"topics": topics}


class PlanFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = _TempDirectory()
        self.data = Path(self._tmp.__enter__())
        (self.data / "state.json").write_text(json.dumps(_synthetic_state(), ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.__exit__(None, None, None)

    def build(self, day: date = DAY, commit: bool = True, payload: dict | None = None,
              bank: list[dict] | None = None, essay_day: bool = False) -> dict:
        with patch.object(qp, "_load_bank", return_value=bank if bank is not None else _synthetic_bank()):
            return qp.build_plan(self.data, day, commit=commit, payload=payload or _recommendations(),
                                 essay_day=essay_day)


class QuestionPlanTest(PlanFixture):
    def test_teaching_roles_normal_and_essay_day(self) -> None:
        payload = _recommendations()
        normal = qp.select_teaching(payload, essay_day=False, top=3)
        self.assertEqual([(x["subject"], x["role"]) for x in normal],
                         [("comprehensive", "综合知识"), ("case", "案例分析"), ("essay", "论文")])
        self.assertEqual([x["topic_id"] for x in normal], ["K09.SYNTH", "C04.SYNTH", "P01.SYNTH"])
        essay = qp.select_teaching(payload, essay_day=True, top=3)
        self.assertEqual([x["subject"] for x in essay], ["essay", "comprehensive", "case"])
        two = qp.select_teaching({"recommended": [{"id": "K09.SYNTH"}, {"id": "C04.SYNTH"}]}, top=3)
        self.assertEqual(len(two), 2)
        self.assertEqual([x["subject"] for x in two], ["comprehensive", "case"])

    def test_full_plan_quotas_caps_slots_and_no_answer_leak(self) -> None:
        plan = self.build()
        self.assertEqual(plan["total_slots"], 33)
        self.assertEqual([s["slot_id"] for s in plan["slots"]], [f"S{i:02d}" for i in range(1, 34)])
        singles = [s for s in plan["slots"] if s["section"] == "single_choice"]
        cases = [s for s in plan["slots"] if s["section"] == "case"]
        essays = [s for s in plan["slots"] if s["section"] == "essay"]
        self.assertEqual((len(singles), len(cases), len(essays)), (30, 2, 1))
        for quota, (expected, _) in qp.QUOTAS.items():
            self.assertEqual(sum(1 for s in singles if s["quota"] == quota), expected)
            self.assertEqual(plan["sections"]["single_choice"]["by_quota"][quota], expected)
        counts: dict[str, int] = {}
        for slot in plan["slots"]:
            counts[slot["topic_id"]] = counts.get(slot["topic_id"], 0) + 1
            if slot["section"] != "essay":
                self.assertFalse(slot["topic_id"].startswith("P"))
        self.assertLessEqual(max(counts.values()), qp.MAX_ONE_DAY)
        self.assertEqual(counts["C04.SYNTH"], 6)  # 4 道单选 + 2 道案例
        self.assertEqual(counts["K09.SYNTH"], 6)
        for case in cases:
            self.assertEqual(case["topic_id"], "C04.SYNTH")
            self.assertLessEqual(len(case["knowledge_points"]), 3)
            self.assertEqual(case["knowledge_points"][0], "C04.SYNTH")
            self.assertLessEqual(case["max_questions"], 2)
            self.assertIn("≤2", case["requirements"]["sub_questions"])
        # 合成案例题库只有一道，第二槽必须诚实标待命题，不能拿判断题或模板充数。
        self.assertEqual([c["status"] for c in cases], ["ready", "to_generate"])
        self.assertEqual([c["item_id"] for c in cases], ["AI-C04-01", None])
        self.assertEqual(len(essays[0]["knowledge_points"]) if "knowledge_points" in essays[0] else 0, 0)
        self.assertEqual(essays[0]["word_range"], [150, 250])
        self.assertEqual(essays[0]["item_id"], "AI-P01-01")
        self.assertEqual(essays[0]["status"], "ready")
        self.assertEqual(plan["teaching"][0]["role"], "综合知识")
        dumped = json.dumps(plan, ensure_ascii=False)
        for secret in ("SECRET-K09", "SECRET-C04", "SECRET-P01"):
            self.assertNotIn(secret, dumped)
        self.assertNotIn("答案：", dumped)
        ready = next(s for s in singles if s["item_id"] == "AI-K09-01")
        self.assertIn("以下哪项正确", ready["stem"])
        gaps = [s for s in plan["slots"] if s["status"] == "to_generate"]
        self.assertEqual(len(gaps), plan["gaps_total"])
        self.assertTrue(all(s.get("instruction") and not s["item_id"] for s in gaps))

    def test_direction_order_reuse_flags_and_ledger_shape(self) -> None:
        plan = self.build()
        k09 = [s for s in plan["slots"] if s["topic_id"] == "K09.SYNTH"]
        self.assertEqual([s["direction"] for s in k09], ["方向A", "方向B", "方向C", "方向D", "方向A", "方向B"])
        self.assertEqual([s["direction_reuse"] for s in k09], [False, False, False, False, True, True])
        self.assertTrue(k09[-1]["same_direction_today"])
        self.assertTrue(all(s["direction_reuse"] for s in k09 if s["same_direction_today"]))
        rotation = json.loads((self.data / "rotation.json").read_text(encoding="utf-8"))
        recent = rotation["topics"]["K09.SYNTH"]["recent"]
        self.assertEqual(len(recent), 3)
        self.assertEqual([r["direction"] for r in recent], ["方向B", "方向A", "方向D"])
        self.assertTrue(all(r["date"] == DAY.isoformat() for r in recent))
        self.assertEqual(rotation["topics"]["K09.SYNTH"]["next_direction"], "方向C")

    def test_next_day_review_and_two_day_limits(self) -> None:
        day1 = self.build(DAY)
        day2 = self.build(DAY + timedelta(days=1))
        self.assertEqual(day2["total_slots"], 33)
        ids1 = {s["item_id"] for s in day1["slots"] if s["item_id"]}
        ids2 = {s["item_id"] for s in day2["slots"] if s["item_id"]}
        self.assertEqual(ids1, {"AI-K09-01", "AI-C04-01", "AI-P01-01"})
        self.assertFalse(ids1 & ids2)
        counts1: dict[str, int] = {}
        counts2: dict[str, int] = {}
        for slot in day1["slots"]:
            counts1[slot["topic_id"]] = counts1.get(slot["topic_id"], 0) + 1
        for slot in day2["slots"]:
            counts2[slot["topic_id"]] = counts2.get(slot["topic_id"], 0) + 1
            self.assertLessEqual(counts2[slot["topic_id"]], qp.MAX_ONE_DAY)
        for tid, count in counts2.items():
            self.assertLessEqual(count + counts1.get(tid, 0), qp.MAX_TWO_DAYS, tid)
        self.assertEqual(day2["next_review_plan"]["yesterday_counts"]["K09.SYNTH"], 6)
        self.assertFalse(any(s.get("capacity_overflow") for s in day2["slots"]))
        # 前日出题单在 commit 时已先落盘，第二日可据此避开 15 天内旧题号。
        self.assertTrue((self.data / "question_plans" / f"{DAY.isoformat()}.json").exists())
        self.assertTrue((self.data / "question_plans" / f"{(DAY + timedelta(days=1)).isoformat()}.json").exists())

    def test_same_day_rebuild_is_idempotent_against_rotation_drift(self) -> None:
        rotation_path = self.data / "rotation.json"
        first = self.build()
        rotation_first = json.loads(rotation_path.read_text(encoding="utf-8"))
        second = self.build()
        rotation_second = json.loads(rotation_path.read_text(encoding="utf-8"))
        first.pop("generated_at", None)
        second.pop("generated_at", None)
        self.assertEqual(first, second)
        self.assertEqual(rotation_first, rotation_second)
        # 当天基线只在同日重建使用，不能改变“最近已用”的真实历史语义。
        entry = rotation_first["topics"]["K09.SYNTH"]
        self.assertEqual(len(entry["recent"]), 3)
        self.assertTrue(all(row["date"] == DAY.isoformat() for row in entry["recent"]))
        self.assertEqual(entry["next_direction"], "方向C")
        self.assertEqual(entry["day_baseline"]["recent"], [])

    def test_bank_item_reuse_15_day_boundary(self) -> None:
        bank = [
            {"id": "AI-K01-01", "考点": "K01.SYNTH", "方向": "方向A", "题型": "单选题", "title": "甲", "raw": ""},
            {"id": "AI-K01-02", "考点": "K01.SYNTH", "方向": "方向B", "题型": "单选题", "title": "乙", "raw": ""},
        ]
        plans = self.data / "question_plans"
        plans.mkdir()
        for offset, expected in [(15, "AI-K01-01"), (14, "AI-K01-02")]:
            old = DAY - timedelta(days=offset)
            (plans / f"{old.isoformat()}.json").write_text(json.dumps({"slots": [
                {"slot_id": "S01", "topic_id": "K01.SYNTH", "item_id": "AI-K01-01", "date": old.isoformat()}
            ]}), encoding="utf-8")
            rot = qp._Rotator(self.data, DAY, {"topics": {}}, bank)
            item, _direction, _flags = rot.pick_item("K01.SYNTH", "single_choice")
            self.assertEqual(item["id"], expected)

    def test_same_day_latest_direction_and_exhausted_reuse_flag(self) -> None:
        bank = [{"id": f"DUMMY-{i}", "考点": "K01.SYNTH", "方向": d, "题型": "判断"}
                for i, d in enumerate(["A", "B", "C", "D"])]
        rot = qp._Rotator(self.data, DAY, {"topics": {}}, bank)
        for expected, reuse in [("A", False), ("B", False), ("C", False), ("D", False), ("A", True), ("B", True)]:
            item, direction, flags = rot.pick_item("K01.SYNTH", "single_choice")
            self.assertIsNone(item)
            self.assertEqual(direction, expected)
            self.assertEqual(flags["direction_reuse"], reuse)
            rot.record("K01.SYNTH", direction, "single_choice", item)
        # 即使方向今日滑出“最近 2 次”，只要今天已经用过就必须标复用。
        self.assertEqual(rot.recent_dirs("K01.SYNTH"), ["B", "A"])
        self.assertNotIn("C", rot.recent_dirs("K01.SYNTH"))
        self.assertIn("C", rot.used_today("K01.SYNTH"))

    def test_extreme_small_profile_marks_capacity_overflow(self) -> None:
        summary = {"K01.SYNTH": {"topic_id": "K01.SYNTH", "name": "唯一考点", "subject": "comprehensive",
                                 "attempts": 1, "wrong": 0, "overdue": None, "due": False, "rec_rank": 0}}
        picks = [{"topic_id": "K01.SYNTH", "subject": "comprehensive"}]
        warnings: list[str] = []
        alloc = qp._allocate_slots(summary, picks, {}, ["K01.SYNTH"], warnings, reserved={})
        self.assertEqual(len(alloc), 30)
        # 前 6 题用满单日上限，其余 24 题被迫溢出但保留槽位并显式标记。
        self.assertFalse(any(a["capacity_overflow"] for a in alloc[:6]))
        self.assertTrue(all(a["capacity_overflow"] for a in alloc[6:]))
        self.assertTrue(any("capacity_overflow" in w for w in warnings))
        self.assertEqual(sum(1 for a in alloc if not a["capacity_overflow"]), qp.MAX_ONE_DAY)


class LessonPlanTest(PlanFixture):
    def test_time_budget_is_independent_of_profile_and_teaching_is_free(self) -> None:
        for payload in (None, {}, {"daily_minutes": 30}, {"profile": {"daily_minutes": 45}}):
            self.assertEqual(lesson_plan._budget(payload, essay_day=False), 95)
            self.assertEqual(lesson_plan._budget(payload, essay_day=True), 95)
        self.assertEqual(lesson_plan.FORMAL_BUDGET, 95)
        self.assertEqual(lesson_plan.DAILY_CAP, 180)
        self.assertEqual(lesson_plan._teaching_minutes(3), (90, 30))
        for top in (1, 2, 3, 4, 6):
            total, per = lesson_plan._teaching_minutes(top)
            self.assertGreaterEqual(total, 60)
            self.assertLessEqual(total, 120)
            self.assertGreaterEqual(per, 15)
            self.assertLessEqual(per, 30)

    def test_rendered_lesson_has_six_sections_real_gaps_and_no_old_wording(self) -> None:
        plan = self.build(commit=True)
        payload = _recommendations()
        index = json.loads((ROOT / "tutor" / "resource-index.json").read_text(encoding="utf-8"))
        text = lesson_plan._render(DAY, payload, plan, index, essay_day=False)
        for heading in ("一、今日定位", "二、教学时段（自由学习）", "三、巩固抽问（备课稿", "四、测验蓝图", "五、时间预算", "六、风险备注"):
            self.assertIn(heading, text)
        self.assertIn("不计入 95 分钟", text)
        self.assertIn("建议投入约 90 分钟", text)
        self.assertIn("每日硬上限 180 分钟", text)
        self.assertIn("待命题", text)
        self.assertIn(f"待命题 {plan['gaps_total']} 道", text)
        self.assertIn("notes/synthetic.md", text)
        self.assertNotIn("{'title'", text)
        for banned in ("当场补 2 道", "碰运气蒙 1-2 道", "靠猜与排除法"):
            self.assertNotIn(banned, text)
        for answer in ("SECRET-K09", "SECRET-C04", "SECRET-P01"):
            self.assertNotIn(answer, text)
        self.assertIn("不计入", text[text.index("二、教学时段"):text.index("三、巩固抽问")])

    def test_essay_day_shows_optional_paper_outside_budget(self) -> None:
        plan = self.build(commit=False, essay_day=True)
        index = json.loads((ROOT / "tutor" / "resource-index.json").read_text(encoding="utf-8"))
        text = lesson_plan._render(DAY, _recommendations(), plan, index, essay_day=True)
        self.assertIn("今日为论文日", text)
        self.assertIn("75 分钟", text)
        self.assertIn("论文段仍只是微写作", text)
        self.assertIn("应试预算合计** | **95 分钟", text)


class ReviewDirectionTest(PlanFixture):
    def test_weekly_report_detects_unmarked_same_day_repeat(self) -> None:
        plans = self.data / "question_plans"
        plans.mkdir()
        (plans / f"{DAY.isoformat()}.json").write_text(json.dumps({"date": DAY.isoformat(), "slots": [
            {"slot_id": "S01", "topic_id": "K01.SYNTH", "direction": "甲方向", "item_id": None},
            {"slot_id": "S02", "topic_id": "K01.SYNTH", "direction": "甲方向", "item_id": None, "direction_reuse": False},
        ]}, ensure_ascii=False), encoding="utf-8")
        repeats = rq.direction_usage(self.data, 7, DAY)
        self.assertEqual(len(repeats), 1)
        self.assertFalse(repeats[0]["explicit"])
        report = rq.render_report([], 7, 7, data_dir=self.data, today=DAY)
        section = report[report.index("## 五、方向轮换复查"):]
        self.assertIn("未标注复用", section)
        self.assertNotIn("未发现重复方向", section)

    def test_report_marks_explicit_reuse_and_ignores_old_events(self) -> None:
        plans = self.data / "question_plans"
        plans.mkdir()
        old = DAY - timedelta(days=8)
        (plans / f"{DAY.isoformat()}.json").write_text(json.dumps({"date": DAY.isoformat(), "slots": [
            {"slot_id": "S01", "topic_id": "K01.SYNTH", "direction": "甲方向", "item_id": "AI-1"},
            {"slot_id": "S02", "topic_id": "K01.SYNTH", "direction": "乙方向", "item_id": "AI-2"},
            {"slot_id": "S03", "topic_id": "K01.SYNTH", "direction": "甲方向", "item_id": None, "direction_reuse": True},
        ]}, ensure_ascii=False), encoding="utf-8")
        (plans / f"{old.isoformat()}.json").write_text(json.dumps({"date": old.isoformat(), "slots": [
            {"slot_id": "S01", "topic_id": "K01.SYNTH", "direction": "甲方向", "item_id": None},
        ]}, ensure_ascii=False), encoding="utf-8")
        repeats = rq.direction_usage(self.data, 7, DAY)
        self.assertEqual([(r["slot_id"], r["explicit"]) for r in repeats], [("S03", True)])
        report = rq.render_report([], 7, 7, data_dir=self.data, today=DAY)
        self.assertIn("已在出题单显式标注", report)
        self.assertNotIn("需复查是否真的候选不足", report)
        empty = rq.render_report([], 7, 7, data_dir=self.data / "empty", today=DAY)
        self.assertIn("未发现重复方向", empty)

    def test_report_ledger_without_plan_is_flagged_for_manual_check(self) -> None:
        (self.data / "rotation.json").write_text(json.dumps({"topics": {"K01.SYNTH": {"recent": [
            {"date": DAY.isoformat(), "direction": "甲方向", "item_id": None},
            {"date": DAY.isoformat(), "direction": "乙方向", "item_id": None},
            {"date": DAY.isoformat(), "direction": "乙方向", "item_id": None},
        ]}}}, ensure_ascii=False), encoding="utf-8")
        repeats = rq.direction_usage(self.data, 7, DAY)
        self.assertEqual(len(repeats), 1)
        self.assertIsNone(repeats[0]["explicit"])
        self.assertEqual(repeats[0]["source"], "rotation账本")
        report = rq.render_report([], 7, 7, data_dir=self.data, today=DAY)
        self.assertIn("请对照当日出题单/教案确认已显式标注", report)

    def test_report_matches_plan_flags_across_two_days(self) -> None:
        plan1 = self.build(DAY)
        plan2 = self.build(DAY + timedelta(days=1))
        expected = set()
        for plan in (plan1, plan2):
            for slot in plan["slots"]:
                if slot["direction_reuse"]:
                    expected.add((plan["date"], slot["slot_id"]))
        repeats = rq.direction_usage(self.data, 7, DAY + timedelta(days=1))
        actual = {(str(r["date"]), str(r["slot_id"])) for r in repeats}
        self.assertTrue(expected)
        self.assertEqual(actual, expected)
        self.assertTrue(all(r["explicit"] is True for r in repeats))
        report = rq.render_report([], 7, 7, data_dir=self.data, today=DAY + timedelta(days=1))
        self.assertIn("已在出题单显式标注", report)
        self.assertNotIn("未发现重复方向", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
