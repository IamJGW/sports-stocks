"""Migration 008 on the Supabase TEST project: net worth at fair value with the sell-now value beside it, the account
value history, and the universal market. Skipped without the keys, and skipped (not failed) on a project that
doesn't have 008 yet.

The tests never join or trade in the universal market: it is shared by every real player, so test users would show
up on its leaderboard. They only read what the Leagues screen reads before you join."""
import unittest
from datetime import datetime, timedelta, timezone

import online
from engine import ledger as L, market_maker as MM
from engine.online import OnlineError

A1, B1 = online.athlete_id("AAA"), online.athlete_id("BBB")
START = 10_000_000


def today():
    return datetime.now(timezone.utc).astimezone(L.EASTERN).date()


class Universal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        online.project()
        online.ensure_season()
        cls.p = online.phones(2)
        cls.robot = online.project()[0]
        online.reset_season()
        try:
            cls.p[0].rpc("universal_market")
        except OnlineError as e:
            raise unittest.SkipTest(f"migration 008 isn't on the test project yet ({e})")

    def setUp(self):
        self.leagues = []

    def tearDown(self):
        online.reset_season()
        for m in self.leagues:
            self.robot.rpc("sweep_league", p_market=m)
            self.assertEqual(self.robot.rpc("check_league", p_market=m), [])

    def league(self):
        got = self.p[0].rpc("create_league", p_name="Test league", p_season=online.SEASON,
                            p_starts_on=today().isoformat(), p_ends_on=(today() + timedelta(days=60)).isoformat(),
                            p_display_name="P1")
        self.p[1].rpc("join_league", p_code=got["join_code"], p_display_name="P2")
        self.leagues.append(got["market_id"])
        return got["market_id"]

    def buy(self, ph, m, a, shares):
        pv = ph.rpc("place_order", p_market=m, p_athlete=a, p_side="buy", p_kind="market", p_shares=shares,
                    p_limit_cents=None, p_preview=True)
        return ph.rpc("place_order", p_market=m, p_athlete=a, p_side="buy", p_kind="market", p_shares=shares,
                      p_limit_cents=pv["worst_cents"], p_preview=False)

    def test_net_worth_is_fair_value_and_sell_now_is_beside_it(self):
        m = self.league()
        cost = self.buy(self.p[0], m, A1, 200)["cents"]
        online.set_fair_value(A1, 61.25)
        acct = self.p[0].rpc("my_account", p_market=m)
        sell = MM.sell_proceeds_cents(61.25, 200, 200, 100.0, online.MM)
        self.assertEqual(acct["starting_cents"], START)
        self.assertEqual(acct["holdings"][0]["value_cents"], 200 * 6125)
        self.assertEqual(acct["holdings"][0]["sell_cents"], sell)
        self.assertEqual(acct["net_worth_cents"], START - cost + 200 * 6125)
        self.assertEqual(acct["sell_now_cents"], START - cost + sell)
        self.assertLess(acct["sell_now_cents"], acct["net_worth_cents"])  # selling all at once costs the spread
        board = {r["display_name"]: r for r in self.p[1].rpc("leaderboard", p_market=m)}
        self.assertEqual(board["P1"]["net_worth_cents"], acct["net_worth_cents"])
        self.assertEqual(board["P1"]["sell_now_cents"], acct["sell_now_cents"])
        self.assertEqual([r["display_name"] for r in self.p[1].rpc("leaderboard", p_market=m)], ["P1", "P2"])

    def test_account_history_ends_at_todays_net_worth(self):
        m = self.league()
        cost = self.buy(self.p[0], m, A1, 100)["cents"] + self.buy(self.p[0], m, B1, 40)["cents"]
        online.set_fair_value(B1, 47.5)
        hist = self.p[0].rpc("account_history", p_market=m)
        acct = self.p[0].rpc("my_account", p_market=m)
        self.assertEqual(hist[-1]["day"], today().isoformat())
        self.assertEqual(hist[-1]["value_cents"], acct["net_worth_cents"])
        self.assertEqual(hist[-1]["cash_cents"], START - cost)
        self.assertEqual(hist[-1]["holdings_cents"], 100 * 5000 + 40 * 4750)
        days = [h["day"] for h in hist]
        self.assertEqual(days, sorted(set(days)))
        empty = self.p[1].rpc("account_history", p_market=m)  # P2 holds nothing: cash only
        self.assertEqual((empty[-1]["value_cents"], empty[-1]["holdings_cents"]), (START, 0))

    def test_account_history_is_only_your_own(self):
        m = self.league()
        self.buy(self.p[0], m, A1, 10)
        outsider = online.phones(3)[2]
        with self.assertRaisesRegex(OnlineError, "aren't in this league"):
            outsider.rpc("account_history", p_market=m)

    def test_the_universal_market_is_open_to_everyone_with_less_cash_and_no_end(self):
        u = self.p[0].rpc("universal_market")
        self.assertEqual(u["starting_cents"], 1_000_000)  # $10,000
        self.assertGreaterEqual(u["players"], 0)
        self.assertIsInstance(u["member"], bool)
        rows = self.robot.select("markets", kind="eq.universal")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ends_on"], "9999-12-31")
        self.assertNotIn(online.SEASON, rows[0]["seasons"])  # the pretend season never joins it
        with self.assertRaises(OnlineError):
            online.anonymous().rpc("universal_market")


if __name__ == "__main__":
    unittest.main()
