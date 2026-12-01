"""The NBA and NHL adapters, on hand-written box scores in ESPN's shape (tests/fixtures/*_9000*.json; see their
_note). They still need a check against a real ESPN download on 1 December (MILESTONE_3_PLAN.md)."""
import copy
import json
import os
import tempfile
import unittest
from datetime import date

from helpers import ECON, ROOT
from adapters import espn_daily as D, espn_nba as B, espn_nhl as H, feeds
from engine import pricing

FIX = os.path.join(ROOT, "tests", "fixtures")


def load(name):
    with open(os.path.join(FIX, name)) as f:
        return json.load(f)


def points(line, sport):
    w = ECON["sports"][sport]["scoring"]
    return round(pricing.score({k: line[k] for k in w}, w), 2)


class NBA(unittest.TestCase):
    def setUp(self):
        self.raw = load("nba_game_900000101.json")

    def test_box_score_parses_and_adds_up(self):
        p = B.parse_game(self.raw)
        self.assertEqual(p["problems"], [])
        self.assertTrue(p["final"])
        self.assertEqual(sorted(p["teams"]), ["DEN", "LAL"])
        jokic = p["lines"]["3112335"]
        self.assertEqual((jokic["pts"], jokic["reb"], jokic["ast"], jokic["stl"], jokic["blk"], jokic["tov"]),
                         (30, 14, 12, 2, 1, 4))
        self.assertEqual((jokic["dbl_dbl"], jokic["tpl_dbl"]), (1, 1))
        self.assertEqual(p["lines"]["3945274"]["dbl_dbl"], 1)   # Doncic: 36 points, 10 assists
        self.assertEqual(p["lines"]["3945274"]["tpl_dbl"], 0)

    def test_fantasy_points_by_hand(self):
        # FanDuel-style: points 1, rebounds 1.2, assists 1.5, steals 3, blocks 3, turnovers -1.
        p = B.parse_game(self.raw)["lines"]
        self.assertEqual(points(p["3112335"], "NBA"), 69.8)    # 30 + 16.8 + 18 + 6 + 3 - 4
        self.assertEqual(points(p["3945274"], "NBA"), 65.8)    # 36 + 10.8 + 15 + 9 + 0 - 5
        self.assertEqual(points(p["1966"], "NBA"), 46.4)       # 23 + 8.4 + 12 + 3 + 3 - 3
        self.assertEqual(points(p["4278129"], "NBA"), 30.5)    # 13 + 12 + 1.5 + 0 + 6 - 2

    def test_did_not_play_has_no_line(self):
        self.assertNotIn("3064290", B.parse_game(self.raw)["lines"])   # Aaron Gordon, coach's decision

    def test_tampered_points_are_caught(self):
        raw = copy.deepcopy(self.raw)
        raw["boxscore"]["players"][0]["statistics"][0]["athletes"][0]["stats"][-1] = "40"
        problems = B.parse_game(raw)["problems"]
        self.assertTrue(any("doesn't match" in x for x in problems))
        self.assertTrue(any("team total" in x for x in problems))
        self.assertTrue(any("final score" in x for x in problems))

    def test_a_missing_column_stops_rather_than_paying_zero(self):
        raw = copy.deepcopy(self.raw)
        raw["boxscore"]["players"][1]["statistics"][0]["keys"][9] = "blockedShots"
        self.assertTrue(any("no blocks column" in x for x in B.parse_game(raw)["problems"]))

    def test_box_score_without_player_stats_is_not_kept(self):
        self.assertTrue(B.has_player_stats(self.raw))
        empty = copy.deepcopy(self.raw)
        for tm in empty["boxscore"]["players"]:
            for a in tm["statistics"][0]["athletes"]:
                a["stats"] = []
        self.assertFalse(B.has_player_stats(empty))

    def test_schedule_keeps_only_the_weeks_games(self):
        games = B.parse_schedule(load("nba_scoreboard_week03.json"), 3)
        self.assertEqual([(g["id"], g["away"], g["home"], g["final"]) for g in games],
                         [("900000101", "DEN", "LAL", True)])

    def test_schedule_of_the_wrong_season_stops(self):
        raw = load("nba_scoreboard_week03.json")
        raw["events"][0]["season"]["year"] = 2026
        with self.assertRaises(D.FeedError):
            B.parse_schedule(raw, 3)

    def test_a_renamed_team_stops_rather_than_going_unpaid(self):
        raw = load("nba_scoreboard_week03.json")
        raw["events"][0]["competitions"][0]["competitors"][0]["team"]["abbreviation"] = "LAK"
        with self.assertRaises(D.FeedError):
            B.parse_schedule(raw, 3)


class NHL(unittest.TestCase):
    def setUp(self):
        self.raw = load("nhl_game_900000201.json")

    def test_box_score_parses_and_adds_up(self):
        p = H.parse_game(self.raw)
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["notes"], [])
        mcdavid = p["lines"]["3895074"]
        self.assertEqual({k: mcdavid[k] for k in H.STAT_KEYS},
                         {"goals": 2, "assists": 2, "shots": 6, "ppg": 1, "ppa": 1, "wins": 0, "goals_against": 0,
                          "saves": 0, "shutouts": 0})
        ingram = p["lines"]["4063522"]
        self.assertEqual((ingram["wins"], ingram["goals_against"], ingram["saves"], ingram["shutouts"]), (1, 2, 18, 0))
        self.assertNotIn("3904177", p["lines"])    # Blackwood, the backup, didn't play

    def test_fantasy_points_by_hand(self):
        # goals 3, assists 2, shots 0.5, power-play goals and assists 0.5 more, wins 4, goals against -1,
        # saves 0.15, shutouts 2.
        p = H.parse_game(self.raw)["lines"]
        self.assertEqual(points(p["3895074"], "NHL"), 14.0)   # McDavid: 6 + 4 + 3 + 0.5 + 0.5
        self.assertEqual(points(p["3114727"], "NHL"), 8.0)    # Draisaitl: 3 + 2 + 2 + 0.5 + 0.5
        self.assertEqual(points(p["3041969"], "NHL"), 9.0)    # MacKinnon: 3 + 2 + 3.5 + 0.5 (power-play assist)
        self.assertEqual(points(p["4352722"], "NHL"), 3.5)    # Bouchard: 2 + 1 + 0.5
        self.assertEqual(points(p["4063522"], "NHL"), 4.7)    # Ingram: 4 - 2 + 2.7
        self.assertEqual(points(p["5622"], "NHL"), 0.0)       # Wedgewood: -3 + 3

    def test_shutout(self):
        raw = copy.deepcopy(self.raw)
        raw["plays"] = [x for x in raw["plays"] if x.get("team", {}).get("id") != "17"]   # COL's goals gone
        col = raw["boxscore"]["players"][0]
        for sec in col["statistics"][:2]:
            for a in sec["athletes"]:
                for k in ("goals", "assists"):
                    a["stats"][sec["keys"].index(k)] = "0"
        raw["header"]["competitions"][0]["competitors"][1]["score"] = "0"
        edm_g = raw["boxscore"]["players"][1]["statistics"][2]
        edm_g["athletes"][0]["stats"][edm_g["keys"].index("goalsAgainst")] = "0"
        edm_g["athletes"][0]["stats"][edm_g["keys"].index("saves")] = "20"
        p = H.parse_game(raw)
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["lines"]["4063522"]["shutouts"], 1)
        self.assertEqual(points(p["lines"]["4063522"], "NHL"), 9.0)   # 4 + 0 + 3 + 2

    def test_shootout_goal_counts_for_the_score_not_the_scorer(self):
        raw = copy.deepcopy(self.raw)
        raw["header"]["competitions"][0]["status"]["type"]["shortDetail"] = "Final/SO"
        raw["header"]["competitions"][0]["competitors"][0]["score"] = "5"
        raw["plays"].append({"id": "9999", "scoringPlay": True, "shootoutPlay": True, "period": {"number": 5},
                             "team": {"id": "6"}, "participants": [{"athlete": {"id": "3895074"}, "type": "scorer"}]})
        p = H.parse_game(raw)
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["lines"]["3895074"]["goals"], 2)

    def test_goals_that_dont_match_the_plays_are_caught(self):
        raw = copy.deepcopy(self.raw)
        sec = raw["boxscore"]["players"][1]["statistics"][0]
        sec["athletes"][2]["stats"][sec["keys"].index("goals")] = "2"   # Hyman given a goal he didn't score
        problems = H.parse_game(raw)["problems"]
        self.assertTrue(any("Zach Hyman" in x for x in problems))
        self.assertTrue(any("final score" in x for x in problems))

    def test_no_scoring_plays_stops(self):
        raw = copy.deepcopy(self.raw)
        del raw["plays"]
        self.assertTrue(any("power-play" in x for x in H.parse_game(raw)["problems"]))

    def test_saves_must_add_up(self):
        raw = copy.deepcopy(self.raw)
        g = raw["boxscore"]["players"][1]["statistics"][2]
        g["athletes"][0]["stats"][g["keys"].index("saves")] = "19"
        self.assertTrue(any("saves" in x for x in H.parse_game(raw)["problems"]))

    def test_two_goalies_on_the_winning_side_leaves_a_note(self):
        raw = copy.deepcopy(self.raw)
        g = raw["boxscore"]["players"][1]["statistics"][2]
        relief = copy.deepcopy(g["athletes"][0])
        relief["athlete"] = {"id": "9300009", "displayName": "Synthetic Relief"}
        stats = relief["stats"]
        for k, v in (("goalsAgainst", "0"), ("shotsAgainst", "2"), ("saves", "2"), ("timeOnIce", "10:00")):
            stats[g["keys"].index(k)] = v
        g["athletes"].append(relief)
        p = H.parse_game(raw)
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["lines"]["4063522"]["wins"], 1)
        self.assertEqual(len(p["notes"]), 1)

    def test_schedule(self):
        games = H.parse_schedule(load("nhl_scoreboard_week05.json"), 6)   # week 6 since opening week moved to 28 Sep
        self.assertEqual([(g["id"], g["away"], g["home"]) for g in games], [("900000201", "COL", "EDM")])


class Weeks(unittest.TestCase):
    def test_weeks_run_monday_to_sunday_from_opening_week(self):
        self.assertEqual(B.week_of("2026-10-19"), 1)
        self.assertEqual(B.week_of("2026-10-25"), 1)
        self.assertEqual(B.week_of("2026-11-02"), 3)
        self.assertEqual(H.week_of(date(2026, 11, 2)), 6)
        self.assertEqual(H.week_of("2026-09-29"), 1)    # ESPN's NHL opening night (checked 1 Dec)
        self.assertEqual(B.week_of("2026-10-20"), 1)    # the NBA's
        self.assertEqual(B.FEED.week_days(3), (date(2026, 11, 2), date(2026, 11, 8)))

    def test_offline_reads_only_the_saved_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            feed = D.DailyFeed("nba", "basketball/nba", B.SEASON, B.WEEK1, 27, B.TEAMS, B.parse_game,
                               B.has_player_stats)
            feed.cache = tmp
            with self.assertRaises(D.FeedError):
                feed.week_schedule(3, offline=True)
            D._write_gz(os.path.join(tmp, "schedule_week03.json.gz"), load("nba_scoreboard_week03.json"))
            D._write_gz(os.path.join(tmp, "game_900000101.json.gz"), load("nba_game_900000101.json"))
            self.assertEqual(len(feed.week_schedule(3, offline=True)), 1)
            self.assertEqual(feed.parse_game(feed.game_summary("900000101", offline=True))["problems"], [])

    def test_feed_for_each_season(self):
        self.assertEqual(feeds.for_season("nba-2027")[0], B)
        self.assertEqual(feeds.for_season("nhl-2027")[0], H)
        self.assertEqual(list(feeds.for_season("nfl-2026")[1]), list(range(1, 19)))
        with self.assertRaises(ValueError):
            feeds.for_season("nba-2026")
        with self.assertRaises(ValueError):
            feeds.for_season("mlb-2027")


if __name__ == "__main__":
    unittest.main()
