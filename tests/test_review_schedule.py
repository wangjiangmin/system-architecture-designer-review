"""块 A：艾宾浩斯扩展阶梯排期的确定性单元测试。

运行：python tests/test_review_schedule.py -v
"""
from __future__ import annotations

import importlib.util
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("tutor_under_test", ROOT / "scripts" / "tutor.py")
assert SPEC and SPEC.loader
TUTOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TUTOR)


POLICY = {
    "review_ladder": "expanding",
    "review_ladder_days": [1, 3, 7, 15, 30, 60],
    "max_interval_days": 30,
    "review_due_priority": "overdue>=3",
    "daily_new_slots": 1,
}


def decide(record: dict, **overrides):
    params = {
        "status": "learning",
        "ratio": 1.0,
        "qualifies": True,
        "skill": "recognition",
        "policy": POLICY,
        "attempted_date": date(2026, 8, 10),
    }
    params.update(overrides)
    return TUTOR.next_interval(record, **params)


class ReviewLadderTest(unittest.TestCase):
    def test_ladder_expands_on_consecutive_successes_and_caps_at_30(self) -> None:
        record: dict = {"streak": 0, "last_interval": 0}
        got = []
        day = date(2026, 8, 10)
        for _ in range(7):
            decision = decide(record, attempted_date=day)
            got.append(decision["interval_days"])
            self.assertEqual(decision["reason"], "expanding")
            self.assertFalse(decision["overdue_reset"])
            record["streak"] = decision["streak"]
            record["last_interval"] = decision["interval_days"]
            record["next_review_at"] = (day + timedelta(days=got[-1])).isoformat()
            day = date.fromisoformat(record["next_review_at"])
        self.assertEqual(got, [1, 3, 7, 15, 30, 30, 30])
        self.assertEqual(record["streak"], 7)

    def test_pass_ready_floor_15_and_ceiling_60(self) -> None:
        got = []
        for streak in (0, 1, 2, 3, 4, 5, 6, 9):
            decision = decide({"streak": streak, "last_interval": 30}, status="pass_ready", skill="production")
            got.append(decision["interval_days"])
        self.assertEqual(got, [15, 15, 15, 15, 30, 60, 60, 60])
        self.assertTrue(all(15 <= days <= 60 for days in got))

    def test_wrong_or_fragile_resets_to_one_day(self) -> None:
        wrong = decide({"streak": 4, "last_interval": 30}, ratio=0.5, qualifies=False)
        self.assertEqual((wrong["interval_days"], wrong["streak"], wrong["reason"]), (1, 0, "wrong_reset"))
        # ratio == 0.6 passes the wrong-reset boundary, but not necessarily qualifies.
        boundary = decide({"streak": 4, "last_interval": 30}, ratio=0.6, qualifies=False)
        self.assertEqual(boundary["reason"], "partial_credit")
        fragile = decide({"streak": 4, "last_interval": 30}, status="fragile")
        self.assertEqual((fragile["interval_days"], fragile["streak"], fragile["reason"]), (1, 0, "fragile_cap"))

    def test_partial_credit_keeps_streak_and_uses_last_interval(self) -> None:
        decision = decide({"streak": 3, "last_interval": 7}, ratio=0.7, qualifies=False)
        self.assertEqual(decision["interval_days"], 7)
        self.assertEqual(decision["streak"], 3)
        self.assertEqual(decision["reason"], "partial_credit")
        first = decide({"streak": 0, "last_interval": None}, ratio=0.7, qualifies=False)
        self.assertEqual(first["interval_days"], 1)

    def test_overdue_beyond_three_days_resets_progression(self) -> None:
        record = {"streak": 4, "last_interval": 30, "next_review_at": "2026-08-01"}
        overdue = decide(record, attempted_date=date(2026, 8, 5))
        self.assertEqual(overdue["overdue_days"], 4)
        self.assertTrue(overdue["overdue_reset"])
        self.assertEqual(overdue["reason"], "overdue_reset")
        self.assertEqual(overdue["interval_days"], 1)
        self.assertEqual(overdue["streak"], 1)
        # Exactly three days late is not beyond the threshold.
        boundary = decide(record, attempted_date=date(2026, 8, 4))
        self.assertEqual(boundary["overdue_days"], 3)
        self.assertFalse(boundary["overdue_reset"])
        self.assertEqual(boundary["reason"], "expanding")
        self.assertEqual(boundary["interval_days"], 30)
        self.assertEqual(boundary["streak"], 5)

    def test_overdue_reset_is_still_one_day_when_answer_is_wrong(self) -> None:
        record = {"streak": 4, "last_interval": 30, "next_review_at": "2026-07-01"}
        decision = decide(record, ratio=0.2, qualifies=False, attempted_date=date(2026, 8, 5))
        self.assertTrue(decision["overdue_reset"])
        self.assertEqual((decision["interval_days"], decision["streak"], decision["reason"]), (1, 0, "wrong_reset"))

    def test_fixed_policy_remains_backward_compatible_by_default(self) -> None:
        fixed = decide({}, policy=None, status="learning", ratio=1.0, qualifies=True)
        self.assertEqual(fixed["interval_days"], 3)
        self.assertEqual(fixed["reason"], "fixed")
        self.assertIsNone(fixed["streak"])

    def test_policy_defaults_are_legacy_fixed_but_new_archive_is_expanding(self) -> None:
        legacy = TUTOR.review_policy({})
        self.assertEqual(legacy["review_ladder"], "fixed")
        self.assertEqual(legacy["daily_new_slots"], 0)
        self.assertEqual(legacy["review_due_priority"], "always")
        self.assertEqual(TUTOR.NEW_ARCHIVE_REVIEW_CONFIG["review_ladder"], "expanding")
        configured = TUTOR.review_policy(TUTOR.NEW_ARCHIVE_REVIEW_CONFIG)
        self.assertEqual(configured["review_ladder_days"], [1, 3, 7, 15, 30, 60])
        self.assertEqual(configured["max_interval_days"], 30)
        self.assertEqual(configured["daily_new_slots"], 1)
        self.assertEqual(configured["review_due_priority"], "overdue>=3")
        for bad in (
            {"review_ladder": "bad"},
            {"review_ladder": "expanding", "review_ladder_days": []},
            {"review_ladder": "expanding", "review_ladder_days": [1, 3, 3]},
            {"review_ladder": "expanding", "max_interval_days": 0},
            {"review_ladder": "expanding", "review_due_priority": "never"},
            {"review_ladder": "expanding", "daily_new_slots": 21},
        ):
            with self.assertRaises(TUTOR.TutorError):
                TUTOR.review_policy(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
