"""Indexes (INDEXES.md): the groups in migration 012 match config/divisions.json, every listed team belongs to one
division, and the reference index math (tools/index_groups.level) gives the hand-worked numbers."""
import csv
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import index_groups as IG  # noqa: E402

SQL = open(os.path.join(ROOT, "db", "migrations", "012_index_units.sql")).read()


class Groups(unittest.TestCase):
    def test_migration_holds_the_config_rows(self):
        self.assertIn(IG.sql_rows(), SQL, "config/divisions.json changed: write a new migration with its rows")

    def test_each_team_in_one_division_and_one_conference(self):
        for sport, s in IG.load()["sports"].items():
            divs = [t for d in s["conferences"].values() for _, ts in d.values() for t in ts]
            self.assertEqual(sorted(divs), sorted(s["teams"]), sport)

    def test_every_listed_team_has_an_index(self):
        known = {(g[1], g[3]) for g in IG.groups() if g[2] == "team"}
        for sport, f in (("NFL", "nfl_2026"), ("NBA", "nba_2027"), ("NHL", "nhl_2027")):
            teams = {r["team"] for r in csv.DictReader(open(os.path.join(ROOT, "data", f"listed_{f}.csv")))} - {"FA"}
            self.assertEqual(teams - {c for sp, c in known if sp == sport}, set(), sport)

    def test_ids_unique(self):
        ids = [g[0] for g in IG.groups()]
        self.assertEqual(len(ids), len(set(ids)))


class Level(unittest.TestCase):
    def test_hand_worked_two_days(self):
        # A: $50 -> $55 and a $1 dividend, then flat. B: $20 -> $18, then $18 -> $19.80 with $0.20.
        # Day 1: (56/50 + 18/20) / 2 = 1.01 -> 101. Day 2: (55/55 + 20/18) / 2 = 1.0555... -> 106.61.
        days = [{"A": (55, 1), "B": (18, 0)}, {"A": (55, 0), "B": (19.8, 0.2)}]
        lv = IG.level({"A": 50, "B": 20}, days)
        self.assertAlmostEqual(lv[0][0], 101.0)
        self.assertAlmostEqual(lv[1][0], 101 * (1 + 20 / 18) / 2, places=9)
        self.assertAlmostEqual(lv[0][1], 100 * (55 / 50 + 18 / 20) / 2)   # prices only

    def test_member_joining_counts_from_his_first_day(self):
        lv = IG.level({"A": 50, "B": 20}, [{"A": (50, 0)}, {"A": (50, 0), "B": (22, 0)}])
        self.assertAlmostEqual(lv[1][0], 100 * (1 + 1.1) / 2)


if __name__ == "__main__":
    unittest.main()
