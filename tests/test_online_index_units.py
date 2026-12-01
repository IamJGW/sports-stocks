"""Index units online (db/migrations/012_index_units.sql, engine/indexes.py), on the Supabase TEST project with a fake
box-score feed. Skipped without the test project's keys.

A pretend NFL season 'zz-index': four athletes on HOU, two on IND (real team codes, so the real groups list them:
the Texans index HOU.NFL, the AFC South AFCS.NFL and the AFC AFC.NFL; the Colts have too few for a team index). A pretend
day: a unit is one holding and touches no athlete; any game of the sport closes every index until the update; a
waiting order fills overnight at the new NAV; an athlete who plays for HOU joins its index at the update; unit holders
at kickoff are paid units x (shares per unit x per-share payouts); tools/index_check.py finds nothing wrong; and the
database refuses an update whose index arithmetic doesn't match."""
import time
import unittest
from datetime import datetime, timedelta, timezone

import online
from helpers import ECON, FakeFeed
from engine import indexes as I, ledger as L, nightly as N, pricing, robot
from engine.online import OnlineError
from tools import index_check

SEASON = "zz-index"
RATE = 0.1
PRIOR = 14.0
FV = pricing.fair_value(pricing.expected_ptg(PRIOR, 1.0, 0, 0, ECON), RATE, ECON, "NFL")
TEAM = {"IX1": "HOU", "IX2": "HOU", "IX3": "HOU", "IX4": "HOU", "IX5": "IND", "IX6": "IND"}
ONLINE = lambda espn: f"{SEASON}:{espn}"  # noqa: E731
HOU = ONLINE("ix-nfl-team-HOU")
AFCS = ONLINE("ix-nfl-AFCS")
AFC = ONLINE("ix-nfl-AFC")


def ensure_season(p):
    p.insert("seasons", [{"id": SEASON, "sport": "NFL", "season": 2026, "rate": RATE, "economy": ECON}],
             on_conflict="id", existing="ignore")
    p.insert("groups", [{"season_id": SEASON, "name": g, "multiplier": 1.0} for g in pricing.sport_groups(ECON, "NFL")],
             on_conflict="season_id,name", existing="ignore")
    p.insert("athletes", [{"id": ONLINE(a), "season_id": SEASON, "espn_id": a, "ticker": a, "name": f"Index {a}",
                           "team": t, "pos": "WR", "grp": "NFL WR/TE", "prior_ppg": PRIOR, "prior_ptg": PRIOR,
                           "start_price": FV, "step_shares": ECON["market_maker"]["dollars_per_step"] / FV,
                           "fair_value": FV} for a, t in TEAM.items()], on_conflict="id", existing="ignore")
    p.update("games", {"status": "STATUS_CANCELED"}, season_id=f"eq.{SEASON}", processed_at="is.null")
    # IX5 joins the Texans in each run's pretend day; between runs he goes back (a roster move: the indexes take it
    # at the next update).
    p.update("athletes", {"team": "IND"}, id=f"eq.{ONLINE('IX5')}")
    p.update("athletes", {"grp": "NFL WR/TE"}, season_id=f"eq.{SEASON}", index_group="is.null")   # first run's typo


def eastern_today():
    return datetime.now(timezone.utc).astimezone(L.EASTERN).date()


def at_4am(d):
    return datetime(d.year, d.month, d.day, 4, tzinfo=L.EASTERN).astimezone(timezone.utc)


class IndexUnits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = online.project()[0]
        cls.ph = online.phones(3)
        ensure_season(cls.p)
        cls.p.rpc("robot_list_indexes", p_season=SEASON)
        cls.run_id = str(int(time.time()))
        cls.week = 100 + int(cls.run_id) % 1_000_000

    def setUp(self):
        self.p.update("games", {"status": "STATUS_CANCELED"}, season_id=f"eq.{SEASON}", processed_at="is.null")
        self.feed = FakeFeed()
        self.today = eastern_today()

    # ---- helpers

    def league(self, phones, ends):
        got = phones[0].rpc("create_league", p_name="Index test", p_season=SEASON,
                            p_starts_on=self.today.isoformat(), p_ends_on=ends.isoformat(), p_display_name="X1")
        for ph in phones[1:]:
            ph.rpc("join_league", p_code=got["join_code"], p_display_name=f"X{ph.n}")
        return got["market_id"]

    def order(self, ph, m, a, side, kind, shares, limit=None):
        if kind == "market":
            limit = ph.rpc("place_order", p_market=m, p_athlete=a, p_side=side, p_kind=kind, p_shares=shares,
                           p_preview=True)["worst_cents"]
        return ph.rpc("place_order", p_market=m, p_athlete=a, p_side=side, p_kind=kind, p_shares=shares,
                      p_limit_cents=limit)

    def game(self, name, kickoff, home, lines):
        gid = f"{name}{self.run_id}"
        self.feed.add_game(gid, self.week, kickoff, home, "RZZ", lines)
        return gid

    def sync(self):
        conn, _ = robot.mirror(self.p, SEASON)
        N.sync_schedule(conn, self.feed, weeks=[self.week])
        robot.push_schedule(self.p, SEASON, conn)

    def run_robot(self, day):
        out = []
        code = robot.run(self.p, SEASON, self.feed, at_4am(day), quiet=True, log=out.append, weeks=[self.week])
        return code, "\n".join(out)

    def index(self, iid):
        return self.p.select("athletes", id=f"eq.{iid}")[0]

    def weights(self, iid):
        seq = max(u["seq"] for u in self.p.select("index_updates", index_id=f"eq.{iid}"))
        return seq, {w["athlete_id"]: w["shares_per_unit"]
                     for w in self.p.select("index_weights", index_id=f"eq.{iid}", seq=f"eq.{seq}")}

    # ---- tests

    def test_a_listed_from_the_real_groups(self):
        rows = {a["id"]: a for a in self.p.select("athletes", season_id=f"eq.{SEASON}", index_group="not.is.null")}
        self.assertEqual(set(rows), {HOU, AFCS, AFC})       # no IND.NFL: two Colts are too few for a team index
        self.assertEqual({rows[i]["ticker"] for i in rows}, {"HOU.NFL", "AFCS.NFL", "AFC.NFL"})
        for i, x in rows.items():
            self.assertEqual((x["team"], x["grp"], x["start_price"]), ("INDEX", "INDEX", 100))
            first = self.p.select("index_updates", index_id=f"eq.{i}", seq="eq.1")[0]
            self.assertEqual(x["step_shares"], 5000 * first["members"] / 100)
            seq, w = self.weights(i)
            fv = {a["id"]: a["fair_value"] for a in self.p.select("athletes", id=f"in.({','.join(w)})")}
            want = I.shares(fv, list(w)) if seq > 1 else {a: 1 / len(w) for a in w}   # listing is equal
            for a, s in w.items():
                self.assertAlmostEqual(s * fv[a], x["fair_value"] * want[a], delta=1e-9 * x["fair_value"])
        # The robot's copy of the season leaves index rows out of the athletes and lists them under indexes.
        d = self.p.rpc("robot_season", p_season=SEASON)
        self.assertEqual(sorted(a["espn_id"] for a in d["athletes"]), sorted(TEAM))
        self.assertEqual(sorted(x["id"] for x in d["indexes"]), sorted(rows))
        self.assertEqual(self.p.rpc("robot_list_indexes", p_season=SEASON), 0)   # listing twice adds nothing

    def test_b_a_pretend_day(self):
        t, t1, t2 = self.today, self.today + timedelta(days=1), self.today + timedelta(days=2)
        p1, p2, _ = self.ph
        m = self.league([p1, p2], ends=t2)

        # A unit is one holding: one trade on the index row, no athlete trades, the market maker's own price.
        hou = self.index(HOU)
        got = self.order(p1, m, HOU, "buy", "market", 10)
        self.assertEqual((got["filled"], got["cents"]), (10, online_cost(hou["fair_value"], 0, 10, hou["step_shares"])))
        trades = self.p.select("trades", market_id=f"eq.{m}")
        self.assertEqual([(t_["athlete_id"], t_["shares"], t_["mm_fair_value"]) for t_ in trades],
                         [(HOU, 10, hou["fair_value"])])
        acct = p1.rpc("my_account", p_market=m)
        self.assertEqual([(h["athlete_id"], h["shares"]) for h in acct["holdings"]], [(HOU, 10)])
        self.assertEqual(acct["holdings"][0]["value_cents"], round(10 * hou["fair_value"] * 100))
        listed = {r["athlete_id"] for r in p1.rpc("market_list", p_market=m)}
        self.assertLessEqual({HOU, AFCS, AFC}, listed)

        # Today a Colts game kicks off: every index of the sport closes, the Texans' too. IX5 plays it for HOU (a
        # trade), so he joins the Texans at the update. Tomorrow the Texans play.
        kick = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=30)
        if L.eastern_day(kick) != t.isoformat():
            self.skipTest("Too close to midnight Eastern.")
        g_ind = self.game("gi", kick, "IND", {"IX5": ("HOU", {"rec": 4, "rec_yd": 50}),
                                              "IX6": ("IND", {"rush_yd": 70, "rush_td": 1})})
        g_hou = self.game("gh", datetime(t1.year, t1.month, t1.day, 13, tzinfo=L.EASTERN), "HOU",
                          {"IX1": ("HOU", {"pass_yd": 250, "pass_td": 2}), "IX2": ("HOU", {"rec": 6, "rec_yd": 90}),
                           "IX5": ("HOU", {"rec": 3, "rec_yd": 30, "rec_td": 1})})
        self.sync()
        preview = p2.rpc("place_order", p_market=m, p_athlete=HOU, p_side="buy", p_kind="market", p_shares=5,
                         p_preview=True)
        self.assertEqual((preview["filled"], preview["market_maker_out"]), (0, True))
        with self.assertRaisesRegex(OnlineError, "market maker is out"):
            p2.rpc("place_order", p_market=m, p_athlete=HOU, p_side="buy", p_kind="market", p_shares=5,
                   p_limit_cents=100_000)
        book = p2.rpc("order_book", p_market=m, p_athlete=HOU)
        self.assertTrue(book["market_maker"]["out"])
        waiting = self.order(p2, m, HOU, "buy", "limit", 5, 100_000)   # $1,000 a unit: fills at his price
        self.assertEqual(waiting["status"], "open")
        seq0, w0 = self.weights(HOU)

        code, out = self.run_robot(t2)
        self.assertEqual(code, 0, out)
        self.assertIn(f"{t.isoformat()}: 1 games", out)
        self.assertIn(f"{t1.isoformat()}: 1 games", out)

        # The waiting order filled overnight at the NAV the first update left.
        ups = {u["seq"]: u for u in self.p.select("index_updates", index_id=f"eq.{HOU}")}
        self.assertEqual(max(ups), seq0 + 2)
        nav_t, nav_t1 = ups[seq0 + 1]["nav"], ups[seq0 + 2]["nav"]
        fill = [t_ for t_ in self.p.select("trades", market_id=f"eq.{m}", buy_order_id=f"eq.{waiting['order_id']}")]
        self.assertEqual([(f["shares"], f["mm_fair_value"], f["mm_held_before"]) for f in fill], [(5, nav_t, 10)])
        self.assertEqual(fill[0]["cents"], online_cost(nav_t, 10, 5, hou["step_shares"]))

        # IX5 joined at the first update; the reset kept NAV, and the five are weighted by fair value, capped.
        w1 = {w["athlete_id"]: w["shares_per_unit"] for w in self.p.select(
            "index_weights", index_id=f"eq.{HOU}", seq=f"eq.{seq0 + 1}")}
        self.assertEqual(set(w1), set(w0) | {ONLINE("IX5")})
        fv_t = {f["athlete_id"]: f["fair_value"] for f in self.p.select("fair_values", day=f"eq.{t.isoformat()}",
                                                                          athlete_id=f"like.{SEASON}:IX*")}
        self.assertAlmostEqual(sum(w0[a] * fv_t[a] for a in w0), nav_t, delta=1e-9 * nav_t)
        want = I.shares(fv_t, list(w1))
        for a, s in w1.items():
            self.assertAlmostEqual(s * fv_t[a], nav_t * want[a], delta=1e-9 * nav_t)

        # The Texans' game pays each unit sum(shares per unit x per-share payout), with IX5 counted, to both holders.
        pays = {r["athlete_id"]: r["per_share"] for r in self.p.select("payouts", game_id=f"eq.{ONLINE(g_hou)}")}
        per = sum(w1[a] * pays[a] for a in w1 if a in pays)
        self.assertGreater(per, 0)
        self.assertAlmostEqual(pays[HOU], per, delta=1e-12 * per)
        paid = {d["member_id"]: (d["shares"], d["cents"])
                for d in self.p.select("dividends", game_id=f"eq.{ONLINE(g_hou)}", athlete_id=f"eq.{HOU}",
                                       market_id=f"eq.{m}")}
        mem = {r["display_name"]: r["id"] for r in self.p.select("members", market_id=f"eq.{m}")}
        self.assertEqual(paid, {mem["X1"]: (10, I.unit_dividend_cents(10, per)),
                                mem["X2"]: (5, I.unit_dividend_cents(5, per))})
        # The Colts game paid the Texans' units only through the weights they held at its kickoff: IX5 counts only
        # if an earlier run's update had put him in (weights hold until the next update, roster moves or not).
        ind = {r["athlete_id"]: r["per_share"] for r in self.p.select("payouts", game_id=f"eq.{ONLINE(g_ind)}")}
        want = sum(w0[a] * ind[a] for a in w0 if a in ind)
        self.assertEqual(HOU in ind, want > 0)
        if want:
            self.assertAlmostEqual(ind[HOU], want, delta=1e-12 * want)
        self.assertIn(AFCS, ind)                                        # the AFC South holds IX6 and IX5
        report = self.p.select("reports", market_id=f"eq.{m}", day=f"eq.{t1.isoformat()}")[0]["body"]
        line = [x for x in report["indexes"] if x["ticker"] == "HOU.NFL"][0]
        self.assertAlmostEqual(line["nav"], nav_t1, delta=1e-9 * nav_t1)

        problems, n = index_check.check_season(self.p, SEASON, log=lambda *_: None)
        self.assertEqual((problems, n), ([], 3))   # NAV here: each run's pretend days repeat dates, so the check
        # above did it by hand
        self.assertEqual(self.p.rpc("check_league", p_market=m), [])

    def test_c_database_refuses_bad_index_arithmetic(self):
        t1 = self.today + timedelta(days=1)
        gid = self.game("gr", datetime(t1.year, t1.month, t1.day, 13, tzinfo=L.EASTERN), "HOU",
                        {"IX3": ("HOU", {"rush_yd": 100, "rush_td": 1})})
        self.sync()
        conn, _, idx = robot.mirror_with_indexes(self.p, SEASON)
        day = t1.isoformat()
        parsed = N.fetch_day(conn, day, self.feed)
        rows = robot.day_rows(self.p, SEASON, conn, day, parsed, N.process_day(conn, day, parsed, at_4am(t1)), idx)
        rows.pop("_indexes")

        def refused(pattern, **change):
            with self.assertRaisesRegex(OnlineError, pattern):
                self.p.rpc("robot_index_day", p_season=SEASON, p_day=day, p={**rows, **change})

        bump = lambda r: {**r, "fair_value": r["fair_value"] * (1 + 1e-6)} if r["id"] == HOU else r  # noqa: E731
        refused("NAV of " + HOU, athletes=[bump(r) for r in rows["athletes"]])
        refused("weights of " + HOU, index_weights=[w for w in rows["index_weights"]
                                                    if not (w["index_id"] == HOU and w["athlete_id"] == ONLINE("IX3"))])
        refused("weights of " + HOU, index_weights=[{**w, "shares_per_unit": w["shares_per_unit"] * 1.001}
                                                    if w["index_id"] == HOU else w for w in rows["index_weights"]])
        # Equal weights (012's rule) are refused since 013 whenever fair values differ.
        fair = {a["id"]: a["fair_value"] for a in rows["athletes"]}
        hou = [w for w in rows["index_weights"] if w["index_id"] == HOU]
        nav = [a["fair_value"] for a in rows["athletes"] if a["id"] == HOU][0]
        if len({round(fair[w["athlete_id"]], 6) for w in hou}) > 1:
            refused("weights of " + HOU, index_weights=[
                {**w, "shares_per_unit": nav / (len(hou) * fair[w["athlete_id"]])} if w["index_id"] == HOU else w
                for w in rows["index_weights"]])
        # A unit payout 0.1% high, with dividends that match it (so robot_day's own recount passes): 012 refuses it.
        per = {x["game_id"]: x["per_share"] * 1.001 for x in rows["payouts"] if x["athlete_id"] == HOU}
        refused("dividend of " + HOU,
                payouts=[{**x, "per_share": per[x["game_id"]]} if x["athlete_id"] == HOU else x for x in rows["payouts"]],
                dividends=[{**d, "cents": I.unit_dividend_cents(d["shares"], per[d["game_id"]])}
                           if d["athlete_id"] == HOU else d for d in rows["dividends"]])
        self.assertIsNone(self.p.select("games", id=f"eq.{ONLINE(gid)}")[0]["processed_at"])   # nothing went in

        got = self.p.rpc("robot_index_day", p_season=SEASON, p_day=day, p=rows)
        self.assertEqual(got["indexes"], 3)
        self.assertEqual(robot.read_back(self.p, rows), [])
        self.assertTrue(self.p.rpc("robot_index_day", p_season=SEASON, p_day=day, p=rows)["skipped"])


def online_cost(fv, held, n, step):
    """The market maker's price for n units (engine/market_maker.py, the same arithmetic as the database)."""
    from engine import market_maker as MM
    return MM.buy_cost_cents(fv, held, n, step, {"spread": 0.04, "lean_per_step": 0.01})


if __name__ == "__main__":
    unittest.main()
