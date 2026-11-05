"""The NBA and NHL listings (150 each, the workbook's rule one season on) and the saves their seasons upload from."""
import csv
import os
import unittest

from helpers import ECON, ROOT
from engine import ledger as L, pricing
from tools import seed_season as S
from tools.upload_season import season_rows


class Listing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nfl = S.nfl_tickers()
        cls.lists = {sport: S.listing(sport) for sport in ("NBA", "NHL")}

    def test_150_each(self):
        for sport, (rows, rate) in self.lists.items():
            self.assertEqual(len(rows), ECON["sports"][sport]["listed"])
            self.assertEqual(len({r["id"] for r in rows}), 150)
            self.assertTrue(all(int(r["gp"]) >= ECON["sports"][sport]["min_games"] for r in rows))
            self.assertGreater(rate, 0)

    def test_the_average_athlete_pays_the_weekly_yield(self):
        # The workbook's pricing rule: a listed athlete's expected weekly dividend / weekly yield = his price, and
        # the leaned prices keep each group's average, so the sport's average price is the target before repeat.
        for sport, (rows, rate) in self.lists.items():
            sp = ECON["sports"][sport]
            for r in rows[:5]:
                weekly = r["prior_ptg"] * sp["games"] * rate / sp["weeks"]
                self.assertAlmostEqual(weekly / ECON["weekly_yield"], r["price"], delta=0.01)
        nba = [r["price"] for r in self.lists["NBA"][0]]
        self.assertAlmostEqual(sum(nba) / len(nba), ECON["target_price"], delta=0.01)   # prices are rounded to cents

    def test_nhl_has_goalies_and_skaters(self):
        groups = {r["group"] for r in self.lists["NHL"][0]}
        self.assertEqual(groups, {"NHL skaters", "NHL goalies"})

    def test_tickers_unique_across_all_three_sports(self):
        nba = {r["ticker"] for r in self.lists["NBA"][0]}
        nhl = {r["ticker"] for r in self.lists["NHL"][0]}
        self.assertEqual((len(nba), len(nhl)), (150, 150))
        self.assertFalse(nba & self.nfl)
        self.assertFalse(nhl & (self.nfl | nba))

    def test_saved_lists_match_the_code(self):
        for sport, (rows, _) in self.lists.items():
            path = os.path.join(ROOT, "data", f"listed_{sport.lower()}_{S.SEASON}.csv")
            with open(path) as f:
                saved = list(csv.DictReader(f))
            self.assertEqual([r["id"] for r in saved], [r["id"] for r in rows])
            self.assertEqual([float(r["price"]) for r in saved], [r["price"] for r in rows])
            self.assertEqual([r["ticker"] for r in saved], [r["ticker"] for r in rows])


class Save(unittest.TestCase):
    def test_save_uploads_as_its_own_season(self):
        for sport in ("NBA", "NHL"):
            conn = S.build_save(sport, ":memory:", used=set())
            sid, rows = season_rows(conn)
            self.assertEqual(sid, f"{sport.lower()}-2027")
            self.assertEqual(rows["seasons"][0]["sport"], sport)
            self.assertEqual(len(rows["athletes"]), 150)
            self.assertEqual({g["name"] for g in rows["groups"]}, set(pricing.sport_groups(ECON, sport)))
            self.assertEqual(rows["games"], [])
            first = S.listing(sport, used=set())[0][0]
            a = L.athlete(conn, first["ticker"])
            self.assertAlmostEqual(a["start_price"], first["price"], places=2)
            self.assertEqual(a["fair_value"], a["start_price"])


if __name__ == "__main__":
    unittest.main()
