"""The bigger NFL list (tools/seed_nfl.py): the 120 listed today unchanged, ESPN's preseason top 240 added, priced
from scaled week-1 projections; and the replay leaves the 120's season exactly as the Mac's save paid it."""
import csv
import os
import sqlite3
import tempfile
import unittest

from helpers import ROOT
from engine import pricing
from tools import seed_nfl as S
try:
    from tools import seed_season   # NBA/NHL lists: only on branch nba-nhl until it merges
except ImportError:
    seed_season = None

HAVE_SAVE = os.path.exists(S.MAC_SAVE)
HAVE_CACHE = os.path.isdir(os.path.join(ROOT, "data", "espn_nfl_2026"))


@unittest.skipUnless(HAVE_SAVE, "needs the Mac's NFL save (save/game.sqlite)")
class Listing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta, cls.old, _ = S.read_mac_save()
        cls.rows = S.listing(cls.meta, cls.old)
        cls.pre = pricing.load_csv(S.PRESEASON)

    def test_everyone_listed_today_stays_exactly_as_is(self):
        by_id = {r["id"]: r for r in self.rows}
        for a in self.old:
            r = by_id[a["id"]]
            self.assertEqual((r["ticker"], r["prior_ptg"], r["price"], r["prior_ppg"], r["group"]),
                             (a["ticker"], a["prior_ptg"], a["start_price"], a["prior_ppg"], a["grp"]))

    def test_preseason_top_240_are_all_listed(self):
        ids = {r["id"] for r in self.rows}
        top = [r["id"] for r in self.pre[:S.TOP]]
        self.assertTrue(set(top) <= ids)
        self.assertEqual(len(ids), len(self.rows))
        self.assertEqual(len(ids), len(set(top) | {a["id"] for a in self.old}))
        self.assertTrue(all(r["pos"] in ("QB", "RB", "WR", "TE") for r in self.rows))

    def test_rookies_and_bounce_backs_are_in(self):
        # Rookies with no 2025 line, and players the old 2025 rule left out, now trade.
        added = [r for r in self.rows if r["why"] != "listed already"]
        self.assertGreater(sum(1 for r in added if r["prior_ppg"] == 0), 20)
        self.assertGreater(sum(1 for r in added if r["prior_ppg"] > 0), 50)

    def test_added_price_is_the_scaled_projection(self):
        scale = S.projection_scale(self.old, {r["id"]: r for r in self.pre})
        for g, k in scale.items():
            self.assertTrue(0.5 < k < 1.0, (g, k))   # ESPN projects a healthy game; the game expects less
        proj = S.filled_projections(self.pre)
        for r in self.rows:
            if r["why"] == "listed already":
                continue
            ptg = proj[r["id"]][0] * scale[r["group"]]
            self.assertAlmostEqual(r["prior_ptg"], round(ptg, 4))
            want = max(0.01, pricing.fair_value(ptg, self.meta["rate"], self.meta["economy"], "NFL"))
            self.assertAlmostEqual(r["price"], round(want, 2))

    def test_missing_projection_comes_from_neighbours_at_his_position(self):
        pre = [{"id": str(i), "pos": "RB", "proj_wk1": v} for i, v in enumerate(["10", "8", "", "6", "4"])]
        pre.insert(2, {"id": "qb", "pos": "QB", "proj_wk1": "30"})   # another position never counts
        got = S.filled_projections(pre)
        self.assertEqual(got["2"], (7.0, True))
        self.assertEqual(got["0"], (10.0, False))

    def test_tickers_unique_across_all_three_sports(self):
        nfl = [r["ticker"] for r in self.rows]
        self.assertEqual(len(nfl), len(set(nfl)))
        if seed_season is None:
            self.skipTest("NBA/NHL lists not on this branch")
        self.assertTrue(set(nfl) <= seed_season.nfl_tickers())
        nba, _ = seed_season.listing("NBA")
        self.assertFalse({r["ticker"] for r in nba} & set(nfl))

    def test_saved_list_matches_the_code(self):
        with open(S.LIST) as f:
            saved = list(csv.DictReader(f))
        self.assertEqual([(r["id"], r["ticker"]) for r in saved], [(r["id"], r["ticker"]) for r in self.rows])
        self.assertEqual([float(r["price"]) for r in saved], [float(r["price"]) for r in self.rows])


@unittest.skipUnless(HAVE_SAVE and HAVE_CACHE, "needs the Mac's NFL save and the saved 2026 box scores")
class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        meta, old, cls.through = S.read_mac_save()
        cls.path = os.path.join(cls.tmp.name, "nfl.sqlite")
        conn = S.build_save(cls.path, meta, S.listing(meta, old))
        S.replay(conn, cls.through)
        S.keep_history(conn)
        conn.close()
        cls.db = sqlite3.connect(cls.path)
        cls.db.execute("ATTACH ? AS m", (f"file:{S.MAC_SAVE}?mode=ro",))

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def one(self, sql):
        return self.db.execute(sql).fetchone()

    def test_the_120_are_paid_exactly_as_the_mac_paid_them(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM stat_lines WHERE athlete_id IN (SELECT id FROM m.athletes)"),
                         self.one("SELECT COUNT(*) FROM m.stat_lines"))
        self.assertEqual(self.one("""SELECT COUNT(*) FROM payouts p JOIN m.payouts q USING (game_id, athlete_id)
            WHERE p.points <> q.points OR p.per_share <> q.per_share OR p.record_time <> q.record_time
               OR p.paid_at <> q.paid_at"""), (0,))
        self.assertEqual(self.one("""SELECT COUNT(*) FROM stat_lines s JOIN m.stat_lines t USING (game_id, athlete_id)
            WHERE s.stats <> t.stats OR s.points <> t.points"""), (0,))

    def test_same_games_processed(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM games WHERE processed_at IS NOT NULL"),
                         self.one("SELECT COUNT(*) FROM m.games WHERE processed_at IS NOT NULL"))

    def test_added_athletes_are_paid_from_the_same_box_scores(self):
        self.assertGreater(self.one("""SELECT COUNT(DISTINCT athlete_id) FROM stat_lines
            WHERE athlete_id NOT IN (SELECT id FROM m.athletes)""")[0], 100)

    def test_the_120_move_only_a_little_from_the_bigger_group_checks(self):
        lo, hi = self.one("""SELECT MIN(a.fair_value / b.fair_value), MAX(a.fair_value / b.fair_value)
                             FROM athletes a JOIN m.athletes b USING (id)""")
        self.assertGreater(lo, 0.95)
        self.assertLess(hi, 1.05)


if __name__ == "__main__":
    unittest.main()
