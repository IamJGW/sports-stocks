"""A real NBA night (Sun 29 Nov 2026, 10 games) and a real NHL night (Sat 28 Nov 2026, 13 games), downloaded from
ESPN on 1 Dec 2026 (tests/fixtures/real/, cut to the parts the adapters read), run through the real adapters and the
real robot code (engine/robot.py) against the in-memory stand-in for the database (tests/fake_project.py).

Every dividend is checked against fantasy points worked out by hand below from the box-score rows, with the workbook's
Scoring sheet (config/economy.json): NBA points 1, rebounds 1.2, assists 1.5, steals 3, blocks 3, turnovers -1;
NHL goals 3, assists 2, shots 0.5, power-play goals and assists 0.5 more, wins 4, goals against -1, saves 0.15."""
import glob
import gzip
import json
import os
import shutil
import tempfile
import unittest

from helpers import ROOT, utc
from adapters import espn_daily as D, espn_nba as B, espn_nhl as H
from engine import robot
from fake_project import FakeProject
from test_robot_three_sports import cents
from tools import seed_season as S

REAL = os.path.join(ROOT, "tests", "fixtures", "real")
NBA_NIGHT, NHL_NIGHT = "2026-11-29", "2026-11-28"


def load(name):
    with gzip.open(os.path.join(REAL, name), "rt") as f:
        return json.load(f)


def real_feed(module, tmp, scoreboard):
    """The sport's real feed reading from a cache holding the real night: its scoreboard as the week's schedule and
    every box score of the night."""
    feed = D.DailyFeed(module.FEED.sport, "x", module.SEASON, module.WEEK1, len(module.WEEKS), module.TEAMS,
                       module.parse_game, module.has_player_stats)
    feed.cache = os.path.join(tmp, module.FEED.sport)
    os.makedirs(feed.cache)
    raw = load(scoreboard)
    week = feed.week_of(NBA_NIGHT if module is B else NHL_NIGHT)
    D._write_gz(os.path.join(feed.cache, f"schedule_week{week:02d}.json.gz"), raw)
    for path in glob.glob(os.path.join(REAL, f"{module.FEED.sport}_game_*.json.gz")):
        D._write_gz(os.path.join(feed.cache, "game_" + path.split("_game_")[1]), load(os.path.basename(path)))
    return feed, week


# By hand, from the box-score rows:
NBA_POINTS = {
    "5104157": 40 + 10 * 1.2 + 3 * 1.5 + 2 * 3 + 7 * 3 - 1,   # Victor Wembanyama (SA): 40 pts 10 reb 3 ast 2 stl 7 blk 1 tov = 82.5
    "3112335": 24 + 8 * 1.2 + 4 * 1.5 + 2 * 3 + 0 * 3 - 3,    # Nikola Jokic (DEN): 24 pts 8 reb 4 ast 2 stl 0 blk 3 tov = 42.6
}
NHL_POINTS = {
    "3899938": 2 * 3 + 3 * 0.5 + 2 * 0.5,                     # Mikko Rantanen (DAL): 2 goals, both power play, 3 shots = 8.5
    "4233536": 1 * 3 + 4 * 2 + 3 * 0.5 + 2 * 0.5,             # Miro Heiskanen (DAL): 1 goal, 4 assists (2 PP), 3 shots = 13.5
    "4196914": 4 - 4 + 35 * 0.15,                             # Jake Oettinger (DAL): win, 4 against, 35 saves = 5.25
    "2976847": 4 - 1 + 16 * 0.15,                             # Andrei Vasilevskiy (TB): win, 1 against, 16 saves = 5.4
}


class RealAdapters(unittest.TestCase):
    def test_every_game_of_both_nights_parses_and_adds_up(self):
        for sport, module, count in (("nba", B, 10), ("nhl", H, 13)):
            files = glob.glob(os.path.join(REAL, f"{sport}_game_*.json.gz"))
            self.assertEqual(len(files), count)
            for path in files:
                p = module.parse_game(load(os.path.basename(path)))
                self.assertTrue(p["final"])
                self.assertEqual(p["problems"], [], path)
                self.assertGreater(len(p["lines"]), 15)

    def test_nhl_power_play_points_come_from_espn_strength(self):
        p = H.parse_game(load("nhl_game_401892819.json.gz"))   # UTA at DAL, 4-7
        pp = {a: (x["ppg"], x["ppa"]) for a, x in p["lines"].items() if x["ppg"] or x["ppa"]}
        self.assertEqual(pp, {"3899938": (2, 0), "4233875": (0, 2), "4233536": (0, 2)})
        self.assertEqual(sum(x["goals"] for x in p["lines"].values() if x["team"] == "DAL"), 7)

    def test_fantasy_points_by_hand(self):
        nba = {**B.parse_game(load("nba_game_401910052.json.gz"))["lines"],
               **B.parse_game(load("nba_game_401910057.json.gz"))["lines"]}
        nhl = {**H.parse_game(load("nhl_game_401892819.json.gz"))["lines"],
               **H.parse_game(load("nhl_game_401892811.json.gz"))["lines"]}
        with open(os.path.join(ROOT, "config", "economy.json")) as f:
            econ = json.load(f)["sports"]
        for lines, points, sport in ((nba, NBA_POINTS, "NBA"), (nhl, NHL_POINTS, "NHL")):
            weights = econ[sport]["scoring"]
            for aid, want in points.items():
                got = sum(lines[aid].get(k, 0) * w for k, w in weights.items())
                self.assertAlmostEqual(got, want, places=9, msg=f"{sport} {aid}")

    def test_schedules_and_season(self):
        nba = B.parse_schedule(load("nba_scoreboard_20261129.json.gz"), B.week_of(NBA_NIGHT))
        nhl = H.parse_schedule(load("nhl_scoreboard_20261128.json.gz"), H.week_of(NHL_NIGHT))
        self.assertEqual((len(nba), len(nhl)), (10, 13))
        self.assertTrue(all(g["final"] for g in nba + nhl))

    def test_week_is_read_day_by_day(self):
        """ESPN refuses a date range, so a week is one request a day, up to the day after today."""
        asked = []

        def get(url):
            asked.append(url.rsplit("dates=", 1)[1])
            return load("nhl_scoreboard_20261128.json.gz") if url.endswith("20261128") else {"events": []}

        with tempfile.TemporaryDirectory() as tmp:
            feed = D.DailyFeed("nhl", "hockey/nhl", H.SEASON, H.WEEK1, 29, H.TEAMS, H.parse_game, H.has_player_stats)
            feed.cache = tmp
            week = feed.week_of(NHL_NIGHT)
            games = feed.week_schedule(week, today=D.date(2026, 11, 27), get=get)
            self.assertEqual(asked, ["20261123", "20261124", "20261125", "20261126", "20261127", "20261128"])
            self.assertEqual(len(games), 13)
            asked.clear()   # the week isn't over, so the saved copy isn't trusted yet
            feed.week_schedule(week, today=D.date(2026, 11, 29), get=get)
            self.assertEqual(len(asked), 7)
            asked.clear()   # the week is over and every saved game is final: no request
            self.assertEqual(len(feed.week_schedule(week, today=D.date(2026, 12, 1), get=get)), 13)
            self.assertEqual(asked, [])
            self.assertEqual(feed.week_schedule(week + 2, today=D.date(2026, 12, 1), get=get), [])   # still to come
            self.assertEqual(asked, [])


class GoalWithoutAShot(unittest.TestCase):
    """EDM 9 at VAN 7, 1 Oct 2026 (a real game; the first NHL catch-up on the test project stopped on it). ESPN
    records one EDM goal with no shot, as the NHL does an own goal, so Lankinen's saves are one more than shots
    against minus goals against. That pays, with a note; one save more than that still stops the day."""
    NAME = "nhl_own_goal_401891829.json.gz"

    def test_parses_with_a_note(self):
        p = H.parse_game(load(self.NAME))
        self.assertEqual(p["problems"], [])
        self.assertTrue(any("Kevin Lankinen" in n and "no shot" in n for n in p["notes"]), p["notes"])
        goalie = [x for x in p["lines"].values() if x["name"] == "Kevin Lankinen"][0]
        self.assertEqual((goalie["saves"], goalie["goals_against"]), (13, 8))

    def test_the_other_wording(self):
        """TOR 7 at EDM 2, 24 Oct: "Jack Roslovic Goal (5), assists: none", a scorer but no shot type."""
        p = H.parse_game(load("nhl_own_goal_401892574.json.gz"))
        self.assertEqual(p["problems"], [])
        self.assertTrue(any("Tristan Jarry" in n and "no shot" in n for n in p["notes"]), p["notes"])

    def test_one_save_too_many_still_stops(self):
        raw = load(self.NAME)
        for t in raw["boxscore"]["players"]:
            for s in t["statistics"]:
                if "saves" in s.get("keys", []):
                    i = s["keys"].index("saves")
                    for a in s["athletes"]:
                        if a["athlete"]["displayName"] == "Kevin Lankinen":
                            a["stats"][i] = "14"
        self.assertTrue(any("Kevin Lankinen" in x for x in H.parse_game(raw)["problems"]))

    def test_without_the_odd_goal_the_strict_rule_holds(self):
        raw = load(self.NAME)
        for p in raw["plays"]:
            if p.get("scoringPlay") and "Goal (" not in p["text"]:
                p["text"] = "Evan Bouchard Goal (2) Wrist Shot, assists: none"
        self.assertTrue(any("Kevin Lankinen" in x for x in H.parse_game(raw)["problems"]))


class TeamsWithNoListedAthlete(unittest.TestCase):
    """No NHL athlete on Calgary or Vancouver is listed for 2026-27, so CGY at VAN (3 Oct) names none and that's
    right. A game with a team that has listed athletes must still name one (else the ids have stopped matching)."""

    class Feed:
        FeedError = Exception

        def __init__(self, teams):
            self.teams = teams

        def game_summary(self, gid, offline=False):
            return gid

        def parse_game(self, raw):
            return {"final": True, "teams": self.teams, "problems": [], "lines": {"999": {}}}

    def check(self, away, home):
        from engine import nightly as N
        g = {"id": "g1", "status": "STATUS_FINAL", "home": home, "away": away}
        return N.check_game(g, self.Feed([away, home]), {"nhl-2027:1"}, True, {"EDM", "DAL"})[0]

    def test_two_teams_without_listed_athletes_pass(self):
        self.assertEqual(self.check("CGY", "VAN"), [])

    def test_a_team_with_listed_athletes_must_name_one(self):
        self.assertTrue(any("no listed athlete" in x for x in self.check("EDM", "VAN")))


class RealNightRobot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = FakeProject()
        self.nba = self.p.add_season(S.build_save("NBA", ":memory:", used=set()))
        self.nhl = self.p.add_season(S.build_save("NHL", ":memory:", used=set()))
        self.rate = {s: self.p.seasons[s]["rate"] for s in (self.nba, self.nhl)}
        self.p.add_market("league", [self.nba, self.nhl], "2026-09-01", "2027-04-30")
        early = "2026-09-01T12:00:00Z"
        self.hold = {f"{self.nba}:{a}": n for a, n in (("5104157", 100), ("3112335", 40))}
        self.hold.update({f"{self.nhl}:{a}": n for a, n in (("3899938", 60), ("4233536", 30), ("4196914", 20),
                                                              ("2976847", 10))})
        for aid, n in self.hold.items():
            self.p.hold("league", "ann", aid, n, early)
        nba_feed, nba_week = real_feed(B, self.tmp, "nba_scoreboard_20261129.json.gz")
        nhl_feed, nhl_week = real_feed(H, self.tmp, "nhl_scoreboard_20261128.json.gz")
        self.feeds = {self.nba: (nba_feed, range(nba_week, nba_week + 1)),
                      self.nhl: (nhl_feed, range(nhl_week, nhl_week + 1))}
        self.log = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_one_run_pays_the_real_night_to_the_cent(self):
        self.assertEqual(robot.run_all(self.p, [self.nba, self.nhl], utc(2026, 11, 30, 14), offline=True, quiet=True,
                                       log=self.log.append, feed_for=self.feeds.get), 0, "\n".join(self.log))
        paid = {d["athlete_id"]: d["cents"] for d in self.p.dividends}
        want = {}
        for points, season in ((NBA_POINTS, self.nba), (NHL_POINTS, self.nhl)):
            for aid, pts in points.items():
                key = f"{season}:{aid}"
                want[key] = cents(self.hold[key], pts, self.rate[season])
        self.assertEqual(paid, want)
        self.assertEqual(self.p.status[self.nba]["last_day"], NBA_NIGHT)
        self.assertEqual(self.p.status[self.nhl]["last_day"], NHL_NIGHT)


if __name__ == "__main__":
    unittest.main()
