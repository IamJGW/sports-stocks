"""Migration 011 on the Supabase TEST project: achievements worked out and kept by the server. Skipped without the
keys, and skipped (not failed) on a project that doesn't have 011 yet.

The robot's batch call is checked through SQL: on the
test project one batch can pass the API's 8 seconds (the pretend testers' piles of leagues).

The test users keep their leagues from earlier runs, so their histories are long: each test clears their achievement
rows first and checks what must be there, with dates checked against the trades themselves. Like the universal-market
tests, these never trade in the real universal market: the universal set is checked by pointing the award at a
pretend league instead (the private function's second argument)."""
import re
import unittest
from datetime import datetime, timedelta, timezone

import online
from engine import ledger as L
from engine.online import OnlineError

A1, B1 = online.athlete_id("AAA"), online.athlete_id("BBB")
UNIVERSAL = {"u-debut", "u-up50", "u-double", "u-100k", "u-income", "u-longhaul", "u-top10", "u-world1"}


def today():
    return datetime.now(timezone.utc).astimezone(L.EASTERN).date()


def when(text):
    """A time from the database or the API, whichever way it's written ('...Z', '+00', '+00:00', 1-6 decimals)."""
    m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d(?::?\d\d)?)$", text)
    zone = "+00:00" if m.group(4) == "Z" else (m.group(4) + ":00" if len(m.group(4)) == 3 else m.group(4))
    return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}.{(m.group(3) or '0').ljust(6, '0')}{zone}")


class Achievements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        online.project()
        online.ensure_season()
        # tester01-03 sit in thousands of pretend leagues from earlier runs, too many to award within a phone's
        # 8 seconds from scratch (a real player has a handful). tester23 and 24 are used only here.
        every = online.phones(24)
        cls.p = [every[22], every[23], every[19]]
        cls.robot = online.project()[0]
        online.reset_season()
        try:
            cls.p[0].rpc("refresh_my_achievements")
        except OnlineError as e:
            raise unittest.SkipTest(f"migration 011 isn't on the test project yet ({e})")

    def setUp(self):
        self.leagues = []
        users = ",".join(online.lit(ph.user_id) for ph in self.p)
        online.sql(f"delete from public.achievements where user_id in ({users})")

    def tearDown(self):
        online.reset_season()
        for m in self.leagues:
            self.robot.rpc("sweep_league", p_market=m)
            self.assertEqual(self.robot.rpc("check_league", p_market=m), [])

    def league(self):
        got = self.p[0].rpc("create_league", p_name="Badges", p_season=online.SEASON,
                            p_starts_on=today().isoformat(), p_ends_on=(today() + timedelta(days=60)).isoformat(),
                            p_display_name="P1")
        for i, ph in enumerate(self.p[1:], 2):
            ph.rpc("join_league", p_code=got["join_code"], p_display_name=f"P{i}")
        self.leagues.append(got["market_id"])
        return got["market_id"]

    def order(self, ph, m, a, side, shares):
        pv = ph.rpc("place_order", p_market=m, p_athlete=a, p_side=side, p_kind="market", p_shares=shares,
                    p_limit_cents=None, p_preview=True)
        return ph.rpc("place_order", p_market=m, p_athlete=a, p_side=side, p_kind="market", p_shares=shares,
                      p_limit_cents=pv["worst_cents"], p_preview=False)

    def stored(self, ph):
        return {r["achievement_id"]: r for r in ph.select("achievements")}

    def test_awarded_with_proven_dates_and_kept_after_selling_down(self):
        m = self.league()
        self.order(self.p[0], m, A1, "buy", 200)
        lim = self.p[0].rpc("place_order", p_market=m, p_athlete=B1, p_side="buy", p_kind="limit", p_shares=1,
                            p_limit_cents=100, p_preview=False)
        self.order(self.p[1], m, B1, "buy", 10)
        online.set_fair_value(A1, 6000.0)          # P1 is far ahead: green, up 10% and #1 of 3

        new = set(self.p[0].rpc("refresh_my_achievements"))
        must = {"first-trade", "limit", "green", "up10", "top"}
        self.assertLessEqual(must, new)
        self.assertFalse(new & UNIVERSAL, "P1 isn't in the universal market")
        rows = self.stored(self.p[0])
        self.assertLessEqual(must, set(rows))
        first = online.sql(f"""select min(t.at) as at from public.trades t join public.members m
                                 on m.id = t.buyer_id or m.id = t.seller_id where m.user_id = {online.lit(self.p[0].user_id)}""")
        self.assertEqual(when(rows["first-trade"]["earned_at"]), when(first[0]["at"]), "earned when the first trade was")
        self.assertIsNone(rows["top"]["market_id"])
        self.assertEqual(self.p[0].rpc("refresh_my_achievements"), [], "nothing is awarded twice")

        # Sell everything, cancel the order, fair value back down: still earned, same dates.
        self.p[0].rpc("cancel_order", p_order=lim["order_id"])
        online.set_fair_value(A1, 50.0)
        self.order(self.p[0], m, A1, "sell", 200)
        later = self.p[0].rpc("refresh_my_achievements")   # a sale can earn a new one (Busy Day), never an old one
        self.assertFalse(set(later) & set(rows), later)
        batch = online.sql("select public.award_all_achievements() as got")[0]["got"]
        self.assertGreaterEqual(batch["players"], 1)
        self.assertIn("next", batch)
        after = self.stored(self.p[0])
        self.assertLessEqual(set(rows), set(after))
        for k in rows:
            self.assertEqual(after[k]["earned_at"], rows[k]["earned_at"], k)

    def test_a_phone_reads_only_its_own_and_writes_nothing(self):
        m = self.league()
        self.order(self.p[0], m, A1, "buy", 5)
        self.order(self.p[1], m, B1, "buy", 5)
        self.p[0].rpc("refresh_my_achievements")
        self.p[1].rpc("refresh_my_achievements")
        mine = self.p[1].select("achievements")
        self.assertTrue(mine)
        self.assertEqual({r["user_id"] for r in mine}, {self.p[1].user_id})
        self.assertEqual(self.p[1].select("achievements", user_id=f"eq.{self.p[0].user_id}"), [])
        try:
            self.assertEqual(online.anonymous().select("achievements"), [])
        except OnlineError:
            pass

        with self.assertRaises(OnlineError):
            self.p[1].request("POST", "achievements", {"user_id": self.p[1].user_id, "achievement_id": "champ"})
        for method, body in (("PATCH", {"earned_at": "2020-01-01T00:00:00Z"}), ("DELETE", None)):
            try:
                self.p[1].request(method, f"achievements?user_id=eq.{self.p[1].user_id}", body)
            except OnlineError:
                pass
        for name, ph in (("award_all_achievements", self.p[1]), ("refresh_my_achievements", online.anonymous())):
            with self.assertRaises(OnlineError, msg=name):
                ph.rpc(name)
        with self.assertRaises(OnlineError):
            self.p[1].rpc("award_achievements", p_user=self.p[1].user_id)
        again = {r["achievement_id"]: r["earned_at"] for r in self.p[1].select("achievements")}
        self.assertEqual(again, {r["achievement_id"]: r["earned_at"] for r in mine}, "nothing changed or went away")
        self.assertNotIn("champ", again)

    def test_universal_set_counts_only_that_market(self):
        m = self.league()
        self.order(self.p[0], m, A1, "buy", 200)
        online.set_fair_value(A1, 6000.0)          # 200 x $6,000 = $1.2M: more than 10x the $100,000 start
        got = online.sql(f"select private.award_achievements({online.lit(self.p[0].user_id)}, {online.lit(m)}) as got")
        try:
            new = set(got[0]["got"])
            self.assertEqual(new & UNIVERSAL, {"u-debut", "u-up50", "u-double", "u-100k"})
            rows = self.stored(self.p[0])
            for k in ("u-debut", "u-up50", "u-double", "u-100k"):
                self.assertEqual(rows[k]["market_id"], m, k)
            debut = online.sql(f"select min(at) as at from public.trades where market_id = {online.lit(m)}")
            self.assertEqual(when(rows["u-debut"]["earned_at"]), when(debut[0]["at"]))
            # P2 traded nothing in it: no universal badges.
            other = online.sql(f"select private.award_achievements({online.lit(self.p[1].user_id)}, {online.lit(m)})"
                               " as got")
            self.assertFalse(set(other[0]["got"]) & UNIVERSAL)
        finally:   # the pretend universal badges never stay on the test users
            users = ",".join(online.lit(ph.user_id) for ph in self.p)
            online.sql(f"delete from public.achievements where user_id in ({users}) and achievement_id like 'u-%'")


if __name__ == "__main__":
    unittest.main()
