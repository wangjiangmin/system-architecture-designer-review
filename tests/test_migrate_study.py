"""迁移历史轮换账本的回归测试（只用临时目录，不接触真实学习数据）。"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import migrate_study  # noqa: E402
from test_tutor import _TempDirectory  # noqa: E402


def _items() -> list[dict[str, str]]:
    return [
        {"id": "AI-K01-01", "考点": "K01.SYNTH", "方向": "方向A", "题型": "单选题", "来源": "[新题] https://example.invalid（2026-12-30）", "title": "甲"},
        {"id": "AI-K01-02", "考点": "K01.SYNTH", "方向": "方向B", "题型": "单选题", "来源": "[变式] 原题＋变量：规模", "title": "乙"},
        {"id": "AI-K01-03", "考点": "K01.SYNTH", "方向": "方向C", "题型": "单选题", "来源": "[新题] 自编", "title": "丙"},
    ]


class SeedRotationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = _TempDirectory()
        self.data = Path(self._tmp.__enter__())
        self.today = datetime.now().astimezone().date()

    def tearDown(self) -> None:
        self._tmp.__exit__(None, None, None)

    def _lesson(self, day: str, lines: list[str]) -> None:
        year, month, date_part = day.split("-")
        folder = self.data / "教案" / year / month
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{int(date_part)}号教案.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_fresh_ledger_is_nested_and_built_from_real_history(self) -> None:
        self._lesson("2000-01-01", ["**AI-K01-01** 标题", "- **AI-K01-02** 只是说明，不是历史"])
        self._lesson("2999-01-01", ["**AI-K01-02** 未来日期不算历史"])
        rotation = migrate_study.seed_rotation(self.data, _items())
        self.assertEqual(set(rotation), {"schema_version", "topics"})
        self.assertEqual(rotation["schema_version"], 1)
        entry = rotation["topics"]["K01.SYNTH"]
        self.assertEqual([r["item_id"] for r in entry["recent"]], ["AI-K01-01"])
        self.assertEqual(entry["recent"][0]["direction"], "方向A")
        self.assertEqual(entry["next_direction"], "方向B")

    def test_legacy_flat_or_mixed_ledger_is_not_trusted(self) -> None:
        self._lesson("2000-01-01", ["**AI-K01-01** 标题"])
        legacy = {
            "schema_version": 1,
            "K01.SYNTH": {
                "recent": [
                    {"date": "2999-01-02", "direction": "方向C", "item_id": "AI-K01-03"},
                    {"date": self.today.isoformat(), "direction": "方向C", "item_id": None},
                ],
                "next_direction": "方向C",
            },
            "topics": {
                "K01.SYNTH": {
                    "recent": [
                        {"date": self.today.isoformat(), "direction": "方向C", "item_id": None},
                        {"date": self.today.isoformat(), "direction": "方向B", "item_id": "AI-K01-02"},
                    ],
                    "next_direction": "方向C",
                },
            },
        }
        # 即使平铺 next_direction 被污染，重建也只信历史并推导下一方向。
        legacy["K01.SYNTH"]["next_direction"] = "方向C"
        legacy["topics"]["K01.SYNTH"]["next_direction"] = "方向C"
        (self.data / "rotation.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        rotation = migrate_study.seed_rotation(self.data, _items())
        entry = rotation["topics"]["K01.SYNTH"]
        self.assertEqual(set(rotation), {"schema_version", "topics"})
        self.assertTrue(all(r["item_id"] for r in entry["recent"]))
        self.assertTrue(all(r["date"] <= self.today.isoformat() for r in entry["recent"]))
        self.assertEqual(entry["recent"][0]["item_id"], "AI-K01-02")
        self.assertEqual(entry["next_direction"], "方向C")

    def test_v1_ledger_keeps_same_day_baseline_and_all_topics_idempotently(self) -> None:
        baseline = {"recent": [{"date": "2000-01-01", "direction": "方向A", "item_id": "AI-K01-01"}], "next_direction": "方向B"}
        v1 = {
            "schema_version": 1,
            "topics": {
                "K01.SYNTH": {
                    "recent": [
                        {"date": self.today.isoformat(), "direction": "方向C", "item_id": None, "type": "单选", "variant": "新题"},
                        {"date": self.today.isoformat(), "direction": "方向B", "item_id": None, "type": "单选", "variant": "变式"},
                    ],
                    "next_direction": "方向A",
                    "updated_for": self.today.isoformat(),
                    "day_baseline": baseline,
                },
                "K99.PENDING": {"recent": [], "next_direction": "待定方向"},
            },
        }
        path = self.data / "rotation.json"
        path.write_text(json.dumps(v1, ensure_ascii=False), encoding="utf-8")
        first = migrate_study.seed_rotation(self.data, _items())
        self.assertEqual(first["topics"]["K01.SYNTH"]["day_baseline"], baseline)
        self.assertEqual(first["topics"]["K01.SYNTH"]["updated_for"], self.today.isoformat())
        self.assertEqual(first["topics"]["K01.SYNTH"]["next_direction"], "方向A")
        self.assertIn("K99.PENDING", first["topics"])
        path.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
        second = migrate_study.seed_rotation(self.data, _items())
        self.assertEqual(first, second)


class AnnotateBankTest(unittest.TestCase):
    def test_duplicate_directions_are_collapsed_and_rerun_is_noop(self) -> None:
        with _TempDirectory() as tmp:
            root = Path(tmp)
            bank = root / "ai-bank"
            bank.mkdir()
            path = bank / "sample.md"
            path.write_text(
                "# 题库\n\n"
                "### AI-K04-01 架构风格选型\n\n- 考点：K04\n- 题型：单选\n"
                "- 方向：架构风格选型\n- 方向：架构风格选型\n- 方向：架构风格选型\n\n题干：示例\n\n"
                "### AI-K04-02 ABSD 产出顺序\n\n- 考点：K04\n- 题型：单选\n\n题干：示例\n",
                encoding="utf-8",
                newline="\n",
            )
            backup = root / "backup"
            changed = migrate_study.annotate_ai_bank(root, backup)
            self.assertEqual(changed, 2)
            repaired = path.read_text(encoding="utf-8")
            lines = repaired.splitlines()
            self.assertEqual(lines.count("- 方向：架构风格选型"), 1)
            self.assertEqual(repaired.count("- 方向：ABSD 方法与产出"), 1)
            self.assertLess(repaired.index("- 题型：单选"), repaired.index("- 方向：架构风格选型"))
            self.assertTrue((backup / "ai-bank-pre-migration" / "sample.md").exists())
            # 第二次执行既不新增行，也不重写文件，返回值应为 0。
            self.assertEqual(migrate_study.annotate_ai_bank(root, backup), 0)
            self.assertEqual(path.read_text(encoding="utf-8"), repaired)
            self.assertEqual(migrate_study.annotate_ai_bank(root, backup), 0)
            self.assertEqual(path.read_text(encoding="utf-8"), repaired)


if __name__ == "__main__":
    unittest.main(verbosity=2)
