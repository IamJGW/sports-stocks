"""The online robot paying NFL, NBA and NHL in one run, offline: the real robot code (engine/robot.py) and the real
adapters' parsing, against an in-memory stand-in for the database (tests/fake_project.py) and saved box scores
(the NFL game is real; the NBA and NHL nights are hand-written in ESPN's shape). Every dividend is checked against
fantasy points worked out by hand in this file.

The 1 December step does the same against the TEST project with a real NBA and NHL night (MILESTONE_3_PLAN.md)."""
import gzip
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from helpers import ROOT, new_market, utc
from adapters import espn_daily as D, espn_nba as B, espn_nfl, espn_nhl as H
from engine import ledger as L, nightly as N, pricing, robot
from fake_project import FakeProject
from tools import seed_season as S
from tools.nightly import online_seasons

FIX = os.path.join(ROOT, "tests", "fixtures")
NFL_GAME = "401872656"   # NE at SEA, week 1 2026 (a real ESPN download)


def daily_feed(module, tmp, files):
    """The sport's real feed reading from a temporary cache that holds only the given fixture files."""
    feed = D.DailyFeed(module.FEED.sport, "x", module.SEASON, module.WEEK1, len(module.WEEKS), module.TEAMS,
                       module.parse_game, module.has_player_stats)
    feed.cache = os.path.join(tmp, module.FEED.sport)
    os.makedirs(feed.cache)
    for target, source in files.items():
        with open(os.path.join(FIX, source)) as f:
            D._write_gz(os.path.join(feed.cache, target), json.load(f))
    return feed


class NFLFeed:
    """espn_nfl's parsing on the saved week 1 game, with its schedule made from the box score's own header."""
    FeedError = espn_nfl.FeedError
    parse_game = staticmethod(espn_nfl.parse_game)

    def __init__(self):
        with gzip.open(os.path.join(FIX, f"game_{NFL_GAME}.json.gz"), "rt") as f:
            self.raw = json.load(f)

    def week_schedule(self, week, offline=False):
        if week != 1:
            return []
        comp = self.raw["header"]["competitions"][0]
        side = {c["homeAway"]: c["team"]["abbreviation"] for c in comp["competitors"]}
        return [{"id": NFL_GAME, "week": 1, "kickoff": comp["date"], "home": side["home"], "away": side["away"],
                 "final": True, "status": "STATUS_FINAL"}]

    def game_summary(self, gid, offline=False):
        return self.raw


def cents(shares, points, rate):
    """The hand check: shares x points x rate, in cents, rounded once (half a cent up)."""
    return int(round(shares * points * rate * 100, 6) + 0.5)


class ThreeSports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = FakeProject()
        self.nfl = self.p.add_season(new_market())
        self.nba = self.p.add_season(S.build_save("NBA", ":memory:", used=set()))
        self.nhl = self.p.add_season(S.build_save("NHL", ":memory:", used=set()))
        self.rate = {s: self.p.seasons[s]["rate"] for s in (self.nfl, self.nba, self.nhl)}
        self.p.add_market("league", [self.nfl, self.nba, self.nhl], "2026-09-01", "2027-04-30")
        self.p.add_market("nfl-only", [self.nfl], "2026-09-01", "2027-01-10")
        # Record time is each game's kickoff. Jokic's game tips off 2026-11-03T02:30Z (9:30 p.m. Eastern, 2 Nov).
        early, game_day = "2026-09-01T12:00:00Z", "2026-11-02T06:00:00Z"   # game_day: 1 a.m. Eastern, before tip-off
        after_tip = "2026-11-03T02:31:00Z"
        self.hold = [
            ("league", "ann", f"{self.nfl}:4431452", 50, early),    # Drake Maye
            ("league", "ann", f"{self.nba}:3112335", 100, early),   # Nikola Jokic
            ("league", "ann", f"{self.nba}:3945274", 40, early),    # Luka Doncic
            ("league", "ann", f"{self.nba}:3064290", 25, early),    # Aaron Gordon, didn't play
            ("league", "ann", f"{self.nhl}:3895074", 60, early),    # Connor McDavid
            ("league", "ann", f"{self.nhl}:4063522", 30, early),    # Connor Ingram, the winning goalie
            ("league", "ann", f"{self.nhl}:5622", 10, early),       # Scott Wedgewood, 0 points
            ("league", "bob", f"{self.nba}:3112335", 7, game_day),  # bought on game day before tip-off: paid
            ("league", "dan", f"{self.nba}:3112335", 9, after_tip), # bought a minute after tip-off: not paid
            ("league", "bob", f"{self.nhl}:3041969", 33, early),    # Nathan MacKinnon
            ("nfl-only", "cat", f"{self.nfl}:4431452", 20, early),  # an NFL-only league is paid NFL only
        ]
        for h in self.hold:
            self.p.hold(*h)
        self.feeds = {
            self.nfl: (NFLFeed(), range(1, 2)),
            self.nba: (daily_feed(B, self.tmp, {"schedule_week03.json.gz": "nba_scoreboard_week03.json",
                                                "game_900000101.json.gz": "nba_game_900000101.json"}), range(3, 4)),
            self.nhl: (daily_feed(H, self.tmp, {"schedule_week06.json.gz": "nhl_scoreboard_week05.json",
                                                "game_900000201.json.gz": "nhl_game_900000201.json"}), range(6, 7)),
        }
        self.log = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_robot(self, seasons=None, now=None):
        return robot.run_all(self.p, seasons or [self.nfl, self.nba, self.nhl], now or utc(2026, 11, 3, 14),
                             offline=True, quiet=True, log=self.log.append, feed_for=self.feeds.get)

    def paid(self):
        return {(d["market_id"], d["member_id"], d["athlete_id"]): d["cents"] for d in self.p.dividends}

    def test_one_run_pays_all_three_sports_to_the_cent(self):
        self.assertEqual(self.run_robot(), 0, "\n".join(self.log))
        nfl, nba, nhl = self.rate[self.nfl], self.rate[self.nba], self.rate[self.nhl]
        want = {
            # Maye, half-PPR: 178 x 0.04 + 4 (1 TD pass) - 3 x 2 (interceptions) + 47 x 0.1 = 9.82
            ("league", "ann", f"{self.nfl}:4431452"): cents(50, 9.82, nfl),
            ("nfl-only", "cat", f"{self.nfl}:4431452"): cents(20, 9.82, nfl),
            # Jokic 69.8 and Doncic 65.8 (test_adapter_nba_nhl has the sums)
            ("league", "ann", f"{self.nba}:3112335"): cents(100, 69.8, nba),
            ("league", "ann", f"{self.nba}:3945274"): cents(40, 65.8, nba),
            ("league", "bob", f"{self.nba}:3112335"): cents(7, 69.8, nba),
            # McDavid 14.0, Ingram 4.7, Wedgewood 0 (a row, paying nothing), MacKinnon 9.0
            ("league", "ann", f"{self.nhl}:3895074"): cents(60, 14.0, nhl),
            ("league", "ann", f"{self.nhl}:4063522"): cents(30, 4.7, nhl),
            ("league", "ann", f"{self.nhl}:5622"): 0,
            ("league", "bob", f"{self.nhl}:3041969"): cents(33, 9.0, nhl),
        }
        self.assertEqual(self.paid(), want)
        # The numbers themselves, so a change in a rate shows up here too.
        self.assertEqual(want[("league", "ann", f"{self.nba}:3112335")], round(100 * 69.8 * nba * 100))
        self.assertGreater(want[("league", "ann", f"{self.nhl}:3895074")], 0)
        for s in (self.nfl, self.nba, self.nhl):
            self.assertEqual(self.p.status[s].get("reason"), None)
        # One report per sport for the day both the NBA and NHL played (010: reports keyed on league, day, season)
        self.assertEqual(sorted(k[2] for k in self.p.reports if k[:2] == ("league", "2026-11-02")),
                         sorted([self.nba, self.nhl]))
        self.assertEqual(self.p.status[self.nba]["last_day"], "2026-11-02")
        self.assertEqual(self.p.status[self.nhl]["last_day"], "2026-11-02")

    def test_per_share_payouts_and_prices(self):
        self.run_robot()
        per = {(p["game_id"], p["athlete_id"]): p for p in self.p.payouts}
        jokic = per[(f"{self.nba}:900000101", f"{self.nba}:3112335")]
        self.assertEqual(jokic["points"], 69.8)
        self.assertAlmostEqual(jokic["per_share"], 69.8 * self.rate[self.nba], places=12)
        self.assertNotIn((f"{self.nba}:900000101", f"{self.nba}:3064290"), per)   # Gordon didn't play
        # A big night lifts the price; fair values move only within the athlete's own season.
        a = self.p.athletes[f"{self.nba}:3112335"]
        self.assertGreater(a["fair_value"], a["start_price"])

    def test_running_again_pays_nothing_twice(self):
        self.assertEqual(self.run_robot(), 0)
        before = dict(self.paid())
        self.assertEqual(self.run_robot(), 0)
        self.assertEqual(self.paid(), before)
        self.assertEqual(len(self.p.dividends), len(before))

    def test_a_bad_nhl_box_score_stops_only_the_nhl(self):
        feed = self.feeds[self.nhl][0]
        path = os.path.join(feed.cache, "game_900000201.json.gz")
        raw = D._read_gz(path)
        raw["header"]["competitions"][0]["competitors"][0]["score"] = "5"   # doesn't match the goals
        D._write_gz(path, raw)
        self.assertEqual(self.run_robot(), 1)
        self.assertEqual(self.p.status[self.nhl]["stopped_on"], "2026-11-02")
        self.assertIn("final score", self.p.status[self.nhl]["reason"])
        paid = self.paid()
        self.assertFalse(any(k[2].startswith(self.nhl) for k in paid))
        self.assertIn(("league", "ann", f"{self.nba}:3112335"), paid)
        self.assertIn(("league", "ann", f"{self.nfl}:4431452"), paid)

    def nhl_not_final(self, status, now):
        """The NHL's 2 Nov game still at `status` when the robot runs at `now`; returns the run's exit code."""
        real = N.fetch_day

        def fetch(conn, day, feed, **kw):
            if feed is self.feeds[self.nhl][0]:
                raise N.NotReady(f"SJ at LA isn't final yet ({status}).")
            return real(conn, day, feed, **kw)
        with mock.patch.object(N, "fetch_day", fetch):
            return self.run_robot(now=now)

    def test_a_late_game_still_playing_at_midnight_is_a_wait(self):
        # GitHub started a run at 00:07 Eastern (10 Dec) during a West Coast game: a wait, not a failure.
        self.assertEqual(self.nhl_not_final("STATUS_IN_PROGRESS", utc(2026, 11, 3, 5, 7)), 0, "\n".join(self.log))
        self.assertEqual(self.p.status[self.nhl]["stopped_on"], "2026-11-02")     # the banner still knows why
        self.assertIn("isn't final yet", self.p.status[self.nhl]["reason"])
        self.assertFalse(any(k[2].startswith(self.nhl) for k in self.paid()))   # nothing paid for the day
        self.assertIn(("league", "ann", f"{self.nba}:3112335"), self.paid())
        self.assertTrue(any(x.startswith("Waiting on 2026-11-02") for x in self.log))

    def test_still_playing_after_9am_fails(self):
        self.assertEqual(self.nhl_not_final("STATUS_IN_PROGRESS", utc(2026, 11, 3, 14, 1)), 1)

    def test_a_game_that_never_started_fails_even_at_midnight(self):
        self.assertEqual(self.nhl_not_final("STATUS_SCHEDULED", utc(2026, 11, 3, 5, 7)), 1)

    def test_a_season_missing_from_the_database_stops_only_itself(self):
        self.assertEqual(self.run_robot([self.nfl, "nba-2099", self.nba]), 1)
        self.assertIn(("league", "ann", f"{self.nba}:3112335"), self.paid())
        self.assertTrue(any("nba-2099" in x for x in self.log))

    def test_robot_seasons_from_config(self):
        self.assertEqual(online_seasons(None, {"season": "nfl-2026"}), ["nfl-2026"])
        self.assertEqual(online_seasons(None, {"season": "nfl-2026", "seasons": ["nfl-2026", "nba-2027"]}),
                         ["nfl-2026", "nba-2027"])
        self.assertEqual(online_seasons("nba-2027, nhl-2027", {"season": "nfl-2026"}), ["nba-2027", "nhl-2027"])


class Recheck(unittest.TestCase):
    def test_nfl_promise_curve_is_not_applied_to_the_nba(self):
        from engine import nightly as N
        conn = S.build_save("NBA", ":memory:", used=set())
        econ = L.economy(conn)
        conn.execute("INSERT INTO games VALUES ('g1', 1, '2026-10-21T00:00:00Z', '2026-10-20', 'DEN', 'LAL', 0, "
                     "'STATUS_FINAL', '2026-10-21T09:00:00Z')")
        first = conn.execute("SELECT id, team, prior_ptg FROM athletes WHERE team IN ('DEN', 'LAL')").fetchone()
        conn.execute("INSERT INTO stat_lines VALUES ('g1', ?, ?, '{}', 10.0)", (first["id"], first["team"]))
        out = {c["group"]: c for c in N.run_recheck(conn, 1, econ)}["NBA"]
        n = conn.execute("SELECT COUNT(*) FROM athletes WHERE team IN ('DEN', 'LAL')").fetchone()[0]
        prior = sum(r[0] for r in conn.execute("SELECT prior_ptg FROM athletes WHERE team IN ('DEN', 'LAL')"))
        self.assertGreater(n, 1)
        self.assertAlmostEqual(out["promised"], prior)   # one team game each, weight 1 (the NFL's week 1 is 1.18)


class TeamGamesPerGame(unittest.TestCase):
    """The NBA and NHL play 3-4 games in a 7-day game week. Team games are counted per game, not per week, so an
    athlete who scores exactly his prior in every game keeps his price, and his group's re-check sees 100%."""

    def check(self, sport, team, opponents):
        from engine import nightly as N
        conn = S.build_save(sport, ":memory:", used=set())
        econ = L.economy(conn)
        a = conn.execute("SELECT id, grp, prior_ptg, fair_value FROM athletes WHERE team = ? "
                         "ORDER BY prior_ptg DESC", (team,)).fetchone()
        mult = conn.execute("SELECT multiplier FROM groups WHERE name = ?", (a["grp"],)).fetchone()[0]
        for i, opp in enumerate(opponents):   # one game week, a game every other day
            day = f"2026-10-{20 + 2 * i}"
            conn.execute("INSERT INTO games VALUES (?, 1, ?, ?, ?, ?, 0, 'STATUS_FINAL', ?)",
                         (f"g{i}", f"{day}T23:30:00Z", day, team, opp, f"{day}T23:59:00Z"))
            conn.execute("INSERT INTO stat_lines VALUES (?, ?, ?, '{}', ?)", (f"g{i}", a["id"], team, a["prior_ptg"]))
        tg, pts, promised = N.season_so_far(conn)[a["id"]]
        self.assertEqual(tg, len(opponents))
        self.assertEqual(promised, len(opponents))
        N.update_fair_values(conn, "2026-10-26", econ)
        fv = conn.execute("SELECT fair_value FROM athletes WHERE id = ?", (a["id"],)).fetchone()[0]
        self.assertAlmostEqual(fv, max(0.01, pricing.fair_value(a["prior_ptg"] * mult, L.meta(conn, "rate"),
                                                                econ, sport)), places=6)
        out = {c["group"]: c for c in N.run_recheck(conn, 1, econ)}[a["grp"]]
        # Promised: each group member's prior x his team's games that week (DEN plays 3, each opponent 1).
        games = {team: len(opponents), **{o: 1 for o in opponents}}
        want = sum(r["prior_ptg"] * games.get(r["team"], 0)
                   for r in conn.execute("SELECT team, prior_ptg FROM athletes WHERE grp = ?", (a["grp"],)))
        self.assertAlmostEqual(out["promised"], want)

    def test_nba_three_game_week(self):
        self.check("NBA", "DEN", ["LAL", "PHX", "UTA"])

    def test_nhl_four_game_week(self):
        self.check("NHL", "TOR", ["MTL", "BOS", "OTT", "DET"])


if __name__ == "__main__":
    unittest.main()


class WeeksToRead(unittest.TestCase):
    """A daily sport reads only weeks with something unpaid, weeks with no games yet, and this week and next."""

    class Daily:
        def week_of(self, day):
            return {"2026-12-01": 7}[day]

    def conn(self, rows):
        import sqlite3
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE games (week INT, processed_at TEXT)")
        c.executemany("INSERT INTO games VALUES (?, ?)", rows)
        return c

    def test_paid_past_weeks_are_skipped(self):
        c = self.conn([(1, "x"), (2, "x"), (3, None), (4, "x"), (6, "x"), (7, None), (8, None)])
        self.assertEqual(robot.weeks_to_read(c, self.Daily(), range(1, 30), "2026-12-01"),
                         [3, 5] + list(range(7, 30)))

    def test_a_first_run_reads_everything(self):
        self.assertEqual(robot.weeks_to_read(self.conn([]), self.Daily(), range(1, 30), "2026-12-01"),
                         list(range(1, 30)))

    def test_the_nfl_reads_all_its_weeks(self):
        c = self.conn([(1, "x")])
        self.assertEqual(robot.weeks_to_read(c, object(), range(1, 19), "2026-12-01"), range(1, 19))
