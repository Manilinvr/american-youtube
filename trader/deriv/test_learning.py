import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from learning import estimate, load_days, refresh, replay


def trade(day, i, won=False):
    return dict(contract_id=f"private-{day}-{i}", day=day, time=f"{day}T08:00:00+00:00",
                scheme="sample", pair="EURUSD", side="CALL", expiry_min=15, stake=20,
                payout_pct=0.8, status="won" if won else "lost", profit=16 if won else -20)


class LearningTest(unittest.TestCase):
    def test_history_only(self):
        days = {}
        for i in range(1, 6):
            day = f"2026-12-0{i}"
            days[day] = [trade(day, j) for j in range(6)]
        tomorrow = "2026-12-06"
        days[tomorrow] = [trade(tomorrow, i, True) for i in range(50)]
        result = list(replay(days))
        self.assertTrue(all(p is None and not flag for _, group in result[:-1] for _, p, flag in group))
        self.assertTrue(all(p == 0.2 and flag for _, p, flag in result[-1][1]))
        self.assertGreater(estimate(sum(days.values(), [])), 0.55)
        self.assertIsNone(estimate(days[tomorrow]))

    def test_only_unique_settled_demo(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "state"
            state.mkdir()
            day = "2026-12-01"
            x = trade(day, 1)
            data = dict(closed=[x, x, dict(trade(day, 2), virtual=True),
                                dict(trade(day, 3), status="open")],
                        open=[trade(day, 4)], virtual=[trade(day, 5)])
            path = state / (day + ".json")
            path.write_text(json.dumps(data))
            self.assertEqual(len(load_days(state)[day]), 1)
            text = refresh(root).read_text()
            self.assertEqual(text, refresh(root).read_text())
            self.assertIn("11:00", text)
            self.assertIn("-20.00 USD", text)
            self.assertNotIn("private-", text)
            data["closed"].append(trade(day, 1, True))
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                refresh(root)
            self.assertEqual(text, next((root / "learning").glob("*.md")).read_text())

    def test_quote_threshold(self):
        days = {}
        for i in range(1, 6):
            day = f"2026-12-0{i}"
            days[day] = [trade(day, j, j < 6) for j in range(10)]
        day = "2026-12-06"
        days[day] = [dict(trade(day, i), payout_pct=p) for i, p in enumerate([0.70, 0.90])]
        self.assertEqual([flag for _, _, flag in list(replay(days))[-1][1]], [True, False])
