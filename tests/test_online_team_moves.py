"""Team moves online: after robot.push_teams moves an athlete, the database's market maker (private.mm_out) steps out
at his new team's kickoff exactly when the offline engine does (ledger.current_team_game), and an athlete the market
maker is out of isn't moved. Runs on the pretend season 'zz-test' of the Supabase TEST project.

Switched off: it writes to a database, and every database step needs Justin's OK first (CEO Desk ask
"Sports Stocks: fix traded athletes' first game", 27 Nov 2026). Remove the skip line once he says yes, and run it on
the sandbox (live project) before the playtest server."""
import unittest
from datetime import timedelta

import online
from engine import ledger as L, robot

A = "AAA1"


def db_out(espn_id):
    aid = online.lit(f"{online.SEASON}:{espn_id}")
    return online.sql(f"select private.mm_out({aid}, now()) is not null as out")[0]["out"]


@unittest.skip("Writes to a database: waiting for Justin's OK on the CEO Desk")
class TeamMovesOnline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = online.project()[0]
        online.ensure_season()

    def setUp(self):
        online.reset_season()

    def tearDown(self):
        self.p.update("athletes", {"team": "AAA"}, id=f"eq.{online.athlete_id('AAA')}")
        online.reset_season()

    def mirror(self):
        conn, _ = robot.mirror(self.p, online.SEASON)
        return conn, online.now() + timedelta(seconds=30)  # after the database's kickoff, whatever the clocks say

    def test_moved_athlete_is_out_for_his_new_teams_game_in_both(self):
        online.kick_off("BBB")
        conn, now = self.mirror()
        self.assertFalse(db_out(A))
        self.assertIsNone(L.current_team_game(conn, L.athlete(conn, A), now))
        result = robot.push_teams(self.p, online.SEASON, conn, {A: ["BBB"]}, now, log=lambda _: None)
        self.assertEqual(result["moved"], [(A, "AAA", "BBB")])
        self.assertEqual(self.p.select("athletes", id=f"eq.{online.athlete_id('AAA')}")[0]["team"], "BBB")
        self.assertTrue(db_out(A))
        self.assertIsNotNone(L.current_team_game(conn, L.athlete(conn, A), now))

    def test_athlete_the_market_maker_is_out_of_stays_put(self):
        online.kick_off("AAA")
        conn, now = self.mirror()
        result = robot.push_teams(self.p, online.SEASON, conn, {A: ["BBB"]}, now, log=lambda _: None)
        self.assertEqual((result["moved"], result["waiting"]), ([], [(A, "AAA", "BBB")]))
        self.assertEqual(self.p.select("athletes", id=f"eq.{online.athlete_id('AAA')}")[0]["team"], "AAA")
        self.assertTrue(db_out(A))


if __name__ == "__main__":
    unittest.main()
