"""Index units (INDEXES.md, 27 Nov design; engine/indexes.py): the update arithmetic by hand, against the simulation
(research/index_fund_sim.py) on the Mac's NFL save when it is there, and the rows the robot sends for a day.
The database's own check of those rows (db/migrations/012_index_units.sql) is tested online in
tests/test_online_index_units.py."""
import os
import re
import sys
import unittest

from helpers import ROOT, FakeFeed, new_market, utc
from engine import indexes as I, ledger as L, nightly as N
from tools import index_groups as IG

SAVES = [os.path.join(ROOT, "save", "game.sqlite"),
         os.path.join(os.path.dirname(ROOT), "sports-exchange", "save", "game.sqlite")]
SAVE = next((p for p in SAVES if os.path.exists(p)), None)
SQL = open(os.path.join(ROOT, "db", "migrations", "012_index_units.sql")).read()


class Step(unittest.TestCase):
    def test_hand_worked_update(self):
        # Two members at $50 and $20: $50 of each, so 1 share of A and 2.5 of B per unit; NAV $100.
        w = {"A": 1.0, "B": 2.5}
        # A scores: $50 -> $55 and pays $1.00 a share in game g1. B: $20 -> $18, pays $0.40 in g2.
        nav, divs, w2 = I.step(w, 100.0, {"A": 55.0, "B": 18.0}, {"g1": {"A": 1.0}, "g2": {"B": 0.4}}, ["A", "B"])
        self.assertAlmostEqual(nav, 55 + 2.5 * 18, places=12)            # $100.00
        self.assertEqual(divs, {"g1": 1.0, "g2": 1.0})                     # 1 x $1.00; 2.5 x $0.40
        self.assertAlmostEqual(w2["A"] * 55, nav / 2, places=12)           # two members: the cap is a half each
        self.assertAlmostEqual(w2["B"] * 18, nav / 2, places=12)
        self.assertAlmostEqual(sum(w2[a] * f for a, f in (("A", 55.0), ("B", 18.0))), nav, places=12)  # reset: no move

    def test_capped_fair_value_shares_by_hand(self):
        # Fair values 100, 50, 20, 20, 10 (total 200): in proportion 50%, 25%, 10%, 10%, 5%. A is capped at 25%; his
        # extra 25% goes to the rest in proportion (B 37.5%, so B is capped too); the last 50% splits 20:20:10.
        sh = I.shares({"A": 100.0, "B": 50.0, "C": 20.0, "D": 20.0, "E": 10.0}, "ABCDE", cap=0.25)
        for a, want in {"A": 0.25, "B": 0.25, "C": 0.2, "D": 0.2, "E": 0.1}.items():
            self.assertAlmostEqual(sh[a], want, places=12)
        nav, _, w = I.step({"A": 0.25}, 100.0, {"A": 100.0, "B": 50.0, "C": 20.0, "D": 20.0, "E": 10.0}, {}, "ABCDE")
        self.assertAlmostEqual(nav, 25.0, places=12)
        self.assertAlmostEqual(w["C"], w["D"], places=12)                  # below the cap: same shares per unit
        self.assertAlmostEqual(w["C"], w["E"], places=12)
        self.assertAlmostEqual(sum(w[a] * f for a, f in {"A": 100, "B": 50, "C": 20, "D": 20, "E": 10}.items()), nav)

    def test_nobody_over_the_cap_means_plain_fair_value_weights(self):
        sh = I.shares({a: 10.0 + i for i, a in enumerate("ABCDEFGH")}, "ABCDEFGH")
        self.assertAlmostEqual(sum(sh.values()), 1.0, places=12)
        self.assertAlmostEqual(sh["H"] / sh["A"], 17 / 10, places=12)

    def test_too_few_to_cap_is_equal(self):
        sh = I.shares({"A": 90.0, "B": 10.0, "C": 1.0}, "ABC")
        self.assertTrue(all(abs(x - 1 / 3) < 1e-12 for x in sh.values()), sh)
        sh = I.shares({"A": 90.0, "B": 10.0, "C": 1.0, "D": 1.0}, "ABCD")
        self.assertTrue(all(abs(x - 0.25) < 1e-12 for x in sh.values()))

    def test_drift_flag(self):
        self.assertEqual(I.WATCH, (25, 400))
        self.assertFalse(I.out_of_range(100.0))
        self.assertTrue(I.out_of_range(24.99))
        self.assertTrue(I.out_of_range(400.01))

    def test_total_return_identity(self):
        # NAV after + dividends = NAV before x the members' average total return.
        w = {"A": 50 / 40.0, "B": 50 / 10.0}
        fair = {"A": 44.0, "B": 9.5}
        nav, divs, _ = I.step(w, 100.0, fair, {"g": {"A": 0.6, "B": 0.25}}, ["A", "B"])
        avg = ((44.0 + 0.6) / 40.0 + (9.5 + 0.25) / 10.0) / 2
        self.assertAlmostEqual(nav + sum(divs.values()), 100.0 * avg, places=12)

    def test_member_joins_and_leaves_without_moving_nav(self):
        nav, _, w = I.step({"A": 2.0}, 100.0, {"A": 50.0, "C": 25.0}, {}, ["A", "C"])
        self.assertEqual(nav, 100.0)
        self.assertEqual(w, {"A": 1.0, "C": 2.0})
        nav, _, w = I.step(w, nav, {"A": 50.0, "C": 30.0}, {}, ["C"])        # A traded away: he leaves at his value
        self.assertEqual(nav, 110.0)
        self.assertEqual(w, {"C": 110.0 / 30.0})

    def test_no_members_keeps_nav_and_pays_nothing(self):
        nav, divs, w = I.step({}, 93.25, {"A": 10.0}, {"g": {"A": 1.0}}, [])
        self.assertEqual((nav, divs, w), (93.25, {}, {}))

    def test_a_game_with_no_member_points_pays_nothing(self):
        _, divs, _ = I.step({"A": 1.0}, 50.0, {"A": 50.0}, {"g": {"A": 0.0}, "h": {"Z": 3.0}}, ["A"])
        self.assertEqual(divs, {})

    def test_unit_dividend_rounds_once_half_cent_up(self):
        self.assertEqual(I.unit_dividend_cents(10, 1.3437), 1344)          # $13.437 -> $13.44
        self.assertEqual(I.unit_dividend_cents(1, 0.005), 1)               # half a cent rounds up
        self.assertEqual(I.unit_dividend_cents(3, 0.1 + 0.2), 90)          # 0.30000000000000004 x 300 is 90 cents


@unittest.skipUnless(SAVE, "no Mac save on this computer")
class AgainstTheSimulation(unittest.TestCase):
    """Every NFL index of the save, every update: engine/indexes.step against index_fund_sim.Fund."""

    @classmethod
    def setUpClass(cls):
        sys.argv = sys.argv[:1]
        from research import index_fund_sim as S
        cls.S = S
        cls.s = S.Season(SAVE)

    def replay(self, teams):
        s = self.s
        mem = [a for a, t in s.team_before[0].items() if t in teams]
        nav, w, out = 100.0, {a: 100.0 / (len(mem) * s.fv_before[0][a]) for a in mem}, []
        for k, d in enumerate(s.days):
            fair = dict(s.fv_before[k], **s.fv[d])
            nxt = s.team_before[k + 1] if k + 1 < len(s.days) else s.team_after_last
            nav, divs, w = I.step(w, nav, fair, {g["id"]: s.pay[g["id"]] for g in s.games[d]},
                                  [a for a, t in nxt.items() if t in teams])
            out.append((d, nav, divs))
        return out

    def test_every_index_matches_to_a_billionth_of_a_cent(self):
        n = 0
        for gid, sport, kind, _, _, teams, _ in IG.groups():
            if sport != self.s.sport:
                continue
            n0 = sum(1 for t in self.s.team_before[0].values() if t in set(teams))
            if n0 == 0 or (kind == "team" and n0 < IG.load()["min_team_members"]):
                continue
            f = self.S.Fund(self.s, gid, teams)
            for k, (d, nav, divs) in enumerate(self.replay(set(teams))):
                self.assertAlmostEqual(nav, f.nav[k + 1], delta=1e-11, msg=f"{gid} {d}")
                sim = {g: per for _, per, g in f.div[k]}
                self.assertEqual(set(divs), set(sim), f"{gid} {d}")
                for g in sim:
                    self.assertAlmostEqual(divs[g], sim[g], delta=1e-11, msg=f"{gid} {d} {g}")
            n += 1
        self.assertGreaterEqual(n, 30)

    def test_texans_worked_example(self):
        # INDEXES.md: after the 18 Oct game the unit is $97.17 and paid $1.344 (four members: the 25% cap is equal
        # weight). Harrison Jr. joins that night, so from then the cap weighting differs from equal: $95.54 after
        # 19 Oct (equal weight gave $95.33) and $1.092 from the 25 Oct game (equal: $1.066).
        days = {d: (nav, divs) for d, nav, divs in self.replay({"HOU"})}
        self.assertEqual(round(days["2026-10-18"][0], 2), 97.17)
        self.assertEqual(round(sum(days["2026-10-18"][1].values()), 3), 1.344)
        self.assertEqual(round(days["2026-10-19"][0], 2), 95.54)
        self.assertEqual(round(sum(days["2026-10-25"][1].values()), 3), 1.092)
        self.assertEqual(I.unit_dividend_cents(10, sum(days["2026-10-18"][1].values())), 1344)


class RobotRows(unittest.TestCase):
    """engine/indexes.day_rows on a day the in-memory save has processed, as engine/robot.py calls it."""

    def setUp(self):
        self.conn = new_market()
        rows = self.conn.execute("SELECT id, team, fair_value FROM athletes ORDER BY id").fetchall()
        self.team = rows[0]["team"]
        self.mem = [r["id"] for r in rows if r["team"] == self.team]
        self.assertGreaterEqual(len(self.mem), 2)
        fv = {r["id"]: r["fair_value"] for r in rows}
        self.index = {"id": "nfl-2026:ix-nfl-team-" + self.team, "ticker": self.team + ".NFL", "name": "Test",
                      "teams": {self.team}, "nav": 100.0,
                      "weights": {a: 100.0 / (len(self.mem) * fv[a]) for a in self.mem}}
        feed = FakeFeed()
        a, b = self.mem[:2]
        feed.add_game("g1", 1, utc(2026, 9, 13, 17), self.team, "ZZZ",
                      {a: (self.team, {"pass_yd": 300, "pass_td": 2}), b: (self.team, {"rec": 6, "rec_yd": 80})})
        N.sync_schedule(self.conn, feed, weeks=[1])
        parsed = N.fetch_day(self.conn, "2026-09-13", feed)
        N.process_day(self.conn, "2026-09-13", parsed, utc(2026, 9, 14, 9))

    def test_rows_for_one_index(self):
        rec = L.kickoff_record_time("2026-09-13T17:00:00Z")
        holders = {(rec, self.index["id"]): [{"market_id": "m", "member_id": "p", "shares": 7}]}
        rows, state, lines = I.day_rows([self.index], self.conn, "nfl-2026", ["g1"], holders, {"nfl-2026:g1": rec})
        fair = {r["id"]: r["fair_value"] for r in self.conn.execute("SELECT id, fair_value FROM athletes")}
        pay = {r["athlete_id"]: r["per_share"] for r in self.conn.execute("SELECT * FROM payouts")}
        w = self.index["weights"]
        nav = sum(w[a] * fair[a] for a in sorted(w))
        per = sum(w[a] * pay.get(a, 0) for a in w)
        self.assertEqual(rows["athletes"], [{"id": self.index["id"], "team": "INDEX", "fair_value": nav}])
        self.assertEqual(rows["fair_values"], [{"athlete_id": self.index["id"], "fair_value": nav}])
        self.assertEqual(len(rows["payouts"]), 1)
        self.assertAlmostEqual(rows["payouts"][0]["per_share"], per, places=12)
        self.assertEqual(rows["dividends"], [{"market_id": "m", "game_id": "nfl-2026:g1", "athlete_id": self.index["id"],
                                              "member_id": "p", "shares": 7,
                                              "cents": int(round(7 * per * 100, 6) + 0.5)}])
        self.assertEqual({r["athlete_id"] for r in rows["index_weights"]}, {"nfl-2026:" + a for a in self.mem})
        want = I.shares(fair, self.mem)
        for r in rows["index_weights"]:
            a = r["athlete_id"].split(":", 1)[1]
            self.assertAlmostEqual(r["shares_per_unit"] * fair[a], nav * want[a], places=10)
        self.assertEqual(state[0]["nav"], nav)
        self.assertEqual(lines[0]["members"], len(self.mem))


class Migration(unittest.TestCase):
    def test_tickers_are_unique_and_never_a_team(self):
        for sport in ("NFL", "NBA", "NHL"):
            gs = [g for g in IG.groups() if g[1] == sport]
            codes = [g[3] for g in gs]
            teams = {g[3] for g in gs if g[2] == "team"}
            self.assertEqual(len(codes), len(set(codes)), sport)
            self.assertFalse({g[3] for g in gs if g[2] != "team"} & teams, sport)

    def test_tickers_are_unique_across_sports(self):
        # 014: HOU.X was both the Texans and the Rockets; the sport in the ticker keeps a multi-sport league apart.
        tickers = [f"{g[3]}.{g[1]}" for g in IG.groups()]
        self.assertEqual(len(tickers), len(set(tickers)))
        sql = open(os.path.join(ROOT, "db", "migrations", "014_index_tickers_by_sport.sql")).read()
        self.assertIn("g.code || '.' || g.sport", sql)

    def test_robot_day_is_untouched_and_wrapped(self):
        self.assertNotIn("function public.robot_day(", SQL)
        self.assertIn("v := public.robot_day(p_season, p_day, p);", SQL)

    def test_index_closes_for_any_game_of_its_season(self):
        body = re.search(r"function private\.mm_out.*?\$\$;", SQL, re.S).group(0)
        self.assertIn("x.index_group is not null or x.team in (g.home, g.away)", body)

    def test_sql_cap_is_the_config_cap(self):
        sql = open(os.path.join(ROOT, "db", "migrations", "013_index_weights_capped.sql")).read()
        self.assertIn(f"greatest({I.MAX_WEIGHT}::double precision, 1.0::double precision / m.n)", sql)

    def test_payouts_still_need_a_stat_line_unless_an_index(self):
        self.assertIn("create trigger payouts_need_a_line before insert on public.payouts", SQL)


if __name__ == "__main__":
    unittest.main()
