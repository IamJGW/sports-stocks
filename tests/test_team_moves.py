"""A traded athlete's market maker steps out at his new team's kickoff, not only from his second game for it.

Before 27 Nov 2026, athletes.team changed only when a game was processed, so during an athlete's first game for his
new team the market maker stayed open at a fair value that lagged the game (2026: Harrison Jr. ARI->HOU week 6,
Cousins LV->MIN and Brissett ARI->BAL week 10). The overnight update now moves athletes to the team ESPN's rosters
list them on (nightly.sync_teams), and both the offline engine and the database read that one column."""
import os
import re
import unittest
from unittest import mock

from helpers import ROOT, FakeFeed, eastern, new_market
from adapters import espn_nfl as E
from engine import ledger as L, nightly as N, robot
from engine.online import OnlineError


class TeamFeed(FakeFeed):
    """The fake feed plus rosters: {athlete_id: [team, ...]}, or an exception to raise."""

    def __init__(self):
        super().__init__()
        self.rosters = {}
        self.roster_calls = 0

    def team_rosters(self, offline=False):
        self.roster_calls += 1
        if isinstance(self.rosters, Exception):
            raise self.rosters
        return None if offline else self.rosters


class TeamMoves(unittest.TestCase):
    def setUp(self):
        self.c = new_market()
        rows = self.c.execute("SELECT * FROM athletes ORDER BY start_price DESC").fetchall()
        self.a = rows[0]                                     # the athlete who is traded
        self.old = self.a["team"]
        self.new = next(r["team"] for r in rows if r["team"] != self.old)
        self.other = next(r["team"] for r in rows if r["team"] not in (self.old, self.new))
        self.feed = TeamFeed()
        # Week 1, Sun 13 Sept 1 p.m.: he plays for his old team. Week 2, Sun 20 Sept 1 p.m.: his new team plays,
        # and he plays for it. His old team has no week 2 game in view.
        self.feed.add_game("g1", 1, eastern(2026, 9, 13, 13), self.old, self.other,
                           {self.a["id"]: (self.old, {"rush_yd": 80})})
        self.feed.add_game("g2", 2, eastern(2026, 9, 20, 13), self.new, self.other,
                           {self.a["id"]: (self.new, {"rush_yd": 120, "rush_td": 2})}, status="STATUS_IN_PROGRESS")
        L.trade(self.c, "you", self.a["ticker"], "buy", 50, eastern(2026, 9, 10))

    def night(self, y, m, d, h=4):
        now = eastern(y, m, d, h)
        N.sync_schedule(self.c, self.feed, weeks=[1, 2])
        for day in N.days_to_process(self.c, L.eastern_day(now)):
            try:
                parsed = N.fetch_day(self.c, day, self.feed)
            except N.NotReady:
                break                                        # the tool stops there too
            N.process_day(self.c, day, parsed, now)
        return now

    def team(self):
        return L.athlete(self.c, self.a["id"])["team"]

    def open_at(self, when):
        try:
            L.quote_trade(self.c, "you", self.a["ticker"], "sell", 10, when)
            return True
        except L.TradeRefused:
            return False

    def test_without_rosters_his_first_game_for_the_new_team_is_open(self):
        """The bug as it was: nothing moves him before the game, so the market maker trades him mid-game."""
        self.night(2026, 9, 14)
        self.assertEqual(self.team(), self.old)
        self.assertTrue(self.open_at(eastern(2026, 9, 20, 14)))

    def test_roster_move_closes_him_for_his_new_teams_game(self):
        self.night(2026, 9, 14)
        self.feed.rosters = {self.a["id"]: [self.new]}          # traded on Tuesday
        result = N.sync_teams(self.c, self.feed.rosters, eastern(2026, 9, 16, 4))
        self.assertEqual(result["moved"], [(self.a["id"], self.old, self.new)])
        self.assertEqual(self.team(), self.new)
        self.assertTrue(self.open_at(eastern(2026, 9, 20, 12, 59)))     # before kickoff: open
        self.assertFalse(self.open_at(eastern(2026, 9, 20, 13)))        # from kickoff: out
        self.assertFalse(self.open_at(eastern(2026, 9, 21, 3)))         # until the update
        self.feed.weeks[2][0]["status"] = "STATUS_FINAL"
        self.feed.boxes["g2"]["final"] = True
        self.night(2026, 9, 21)
        self.assertEqual(self.team(), self.new)                          # his stat line agrees
        self.assertTrue(self.open_at(eastern(2026, 9, 21, 5)))

    def test_he_is_not_moved_while_a_game_of_his_old_team_waits_to_be_paid(self):
        """Moving him then would reopen him while that game's points are known but unpaid."""
        self.feed.weeks[1][0]["status"] = "STATUS_IN_PROGRESS"   # g1's box score never came in on Monday
        self.night(2026, 9, 14)
        self.assertFalse(self.open_at(eastern(2026, 9, 14, 9)))
        result = N.sync_teams(self.c, {self.a["id"]: [self.new]}, eastern(2026, 9, 14, 9))
        self.assertEqual((result["moved"], result["waiting"]), ([], [(self.a["id"], self.old, self.new)]))
        self.assertEqual(self.team(), self.old)
        self.assertFalse(self.open_at(eastern(2026, 9, 14, 9)))   # still out
        # Tuesday: g1 is paid (its stat line says the old team), then the roster move goes through.
        self.feed.weeks[1][0]["status"] = "STATUS_FINAL"
        now = self.night(2026, 9, 15)
        self.assertEqual(self.team(), self.old)
        self.assertEqual(N.sync_teams(self.c, {self.a["id"]: [self.new]}, now)["moved"],
                         [(self.a["id"], self.old, self.new)])
        self.assertFalse(self.open_at(eastern(2026, 9, 20, 13, 30)))

    def test_free_agents_and_two_roster_players_stay_put(self):
        self.night(2026, 9, 14)
        now = eastern(2026, 9, 16, 4)
        self.assertEqual(N.sync_teams(self.c, {}, now), {"moved": [], "waiting": [], "unclear": []})
        self.assertEqual(N.sync_teams(self.c, None, now)["moved"], [])
        result = N.sync_teams(self.c, {self.a["id"]: [self.new, self.other]}, now)
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["unclear"], [(self.a["id"], sorted([self.new, self.other]))])
        self.assertEqual(self.team(), self.old)
        self.assertIn("left as is", N.teams_text(self.c, result))

    def test_nobody_moves_when_rosters_agree(self):
        here = {r["id"]: [r["team"]] for r in self.c.execute("SELECT id, team FROM athletes")}
        before = [tuple(r) for r in self.c.execute("SELECT id, team, fair_value FROM athletes ORDER BY id")]
        self.assertEqual(N.sync_teams(self.c, here, eastern(2026, 9, 16, 4))["moved"], [])
        self.assertEqual([tuple(r) for r in self.c.execute("SELECT id, team, fair_value FROM athletes ORDER BY id")],
                         before)


class RecordingProject:
    """Stands in for engine.online.Project in push_teams: keeps every update."""

    def __init__(self):
        self.updates = []

    def update(self, table, values, **filters):
        self.updates.append((table, values, filters))


class RobotPushesMoves(unittest.TestCase):
    def setUp(self):
        self.c = new_market()
        self.a, self.b = self.c.execute("SELECT * FROM athletes ORDER BY id LIMIT 2").fetchall()
        self.new = "ZZZ" if self.a["team"] != "ZZZ" else "YYY"

    def test_each_move_updates_one_row_still_on_the_old_team(self):
        p, said = RecordingProject(), []
        rosters = {self.a["id"]: [self.new], self.b["id"]: [self.b["team"]]}
        result = robot.push_teams(p, "nfl-2026", self.c, rosters, eastern(2026, 9, 16, 4), log=said.append)
        self.assertEqual(result["moved"], [(self.a["id"], self.a["team"], self.new)])
        self.assertEqual(p.updates, [("athletes", {"team": self.new},
                                      {"id": f"eq.nfl-2026:{self.a['id']}", "team": f"eq.{self.a['team']}"})])
        self.assertEqual(len(said), 1)
        self.assertIn(f"{self.a['team']} -> {self.new}", said[0])

    def test_held_moves_are_not_sent(self):
        self.c.execute("INSERT INTO games (id, week, kickoff, day, home, away, status) VALUES "
                       "('g1', 1, ?, '2026-09-13', ?, 'QQQ', 'STATUS_IN_PROGRESS')",
                       (L.utc_text(eastern(2026, 9, 13, 13)), self.a["team"]))
        p = RecordingProject()
        result = robot.push_teams(p, "nfl-2026", self.c, {self.a["id"]: [self.new]}, eastern(2026, 9, 13, 15),
                                  log=lambda _: None)
        self.assertEqual(p.updates, [])
        self.assertEqual(len(result["waiting"]), 1)


def roster(abbr, ids, year=E.SEASON):
    return {"season": {"year": year}, "team": {"abbreviation": abbr},
            "athletes": [{"position": "offense", "items": [{"id": i} for i in ids[:30]]},
                         {"position": "injuredReserveOrOut", "items": [{"id": i} for i in ids[30:]]}]}


class RosterFeed(unittest.TestCase):
    def test_rosters_read_every_list_and_flag_two_roster_players(self):
        hou = [str(1000 + i) for i in range(45)]
        ari = [str(2000 + i) for i in range(44)] + ["1044"]       # 1044 on IR in HOU and listed by ARI too
        where = E.parse_rosters({"HOU": roster("HOU", hou), "ARI": roster("ARI", ari)})
        self.assertEqual(where["1000"], ["HOU"])
        self.assertEqual(where["1040"], ["HOU"])                  # injured reserve counts
        self.assertEqual(sorted(where["1044"]), ["ARI", "HOU"])

    def test_wrong_season_wrong_team_or_short_roster_is_refused(self):
        ids = [str(i) for i in range(45)]
        for bad in ({"HOU": roster("HOU", ids, year=E.SEASON + 1)}, {"HOU": roster("ARI", ids)},
                    {"HOU": roster("HOU", ids[:20])}):
            with self.assertRaises(E.FeedError):
                E.parse_rosters(bad)

    def test_team_list_must_have_32_teams(self):
        raw = {"sports": [{"leagues": [{"teams": [{"team": {"id": str(i), "abbreviation": f"T{i}"}}
                                                  for i in range(32)]}]}]}
        self.assertEqual(len(E.parse_teams(raw)), 32)
        raw["sports"][0]["leagues"][0]["teams"].pop()
        with self.assertRaises(E.FeedError):
            E.parse_teams(raw)
        with self.assertRaises(E.FeedError):
            E.parse_teams({})

    def test_offline_reads_no_rosters(self):
        self.assertIsNone(E.team_rosters(offline=True))

    def test_team_list_in_an_odd_shape_is_refused(self):
        def teams(rows):
            return {"sports": [{"leagues": [{"teams": rows}]}]}
        good = [{"team": {"id": str(i), "abbreviation": f"T{i}"}} for i in range(32)]
        for bad in (None, [], "teams", {"sports": {}}, {"sports": [{"leagues": "x"}]}, teams(None), teams("x" * 32),
                    teams({f"T{i}": i for i in range(32)}), teams([["T"]] * 32),
                    teams(good[:31] + [{"team": {"abbreviation": "T31"}}]),
                    teams(good[:31] + [{"team": {"id": "31", "abbreviation": None}}]),
                    teams(good[:31] + [{"team": {"id": None, "abbreviation": "T31"}}]),
                    teams(good[:31] + [{"team": {"id": "31", "abbreviation": "T0"}}])):
            with self.assertRaises(E.FeedError, msg=repr(bad)[:80]):
                E.parse_teams(bad)

    def test_roster_in_an_odd_shape_is_refused(self):
        ids = [str(i) for i in range(45)]
        good = roster("HOU", ids)

        def changed(**parts):
            return {**good, **parts}
        no_id = changed(athletes=[{"items": [{"id": i} for i in ids] + [{"name": "No Id"}]}])
        null_id = changed(athletes=[{"items": [{"id": i} for i in ids] + [{"id": None}]}])
        for bad in (None, [], "roster", changed(season=None), changed(season="2026"), changed(season=[2026]),
                    changed(team=None), changed(team="HOU"), changed(athletes=None), changed(athletes="x"),
                    changed(athletes={"offense": ids}), changed(athletes=[None]), changed(athletes=[["x"]]),
                    changed(athletes=[{"items": None}]), changed(athletes=[{"items": "abc"}]),
                    changed(athletes=[{"items": {"a": 1}}]), changed(athletes=[{"items": [None]}]),
                    changed(athletes=[{"items": [ids]}]), no_id, null_id):
            with self.assertRaises(E.FeedError, msg=repr(bad)[:80]):
                E.parse_rosters({"HOU": bad})
        self.assertEqual(len(E.parse_rosters({"HOU": good})), 45)   # the well-formed one still reads

    def test_a_reply_that_is_not_json_is_a_feed_error(self):
        class Reply:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"<html>Service Unavailable</html>"
        with mock.patch.object(E.urllib.request, "urlopen", lambda *a, **k: Reply()), \
                mock.patch.object(E.time, "sleep", lambda s: None):
            with self.assertRaises(E.FeedError):
                E.team_rosters()


class OddProject(RecordingProject):
    """Stands in for engine.online.Project for a whole robot run with nothing to pay: keeps every rpc."""

    def __init__(self):
        super().__init__()
        self.rpcs = []

    def rpc(self, name, **args):
        self.rpcs.append(name)
        return []

    def select(self, table, **filters):
        return [{"id": "m1"}] if table == "markets" else []


class RobotSurvivesOddRosters(unittest.TestCase):
    def test_odd_roster_reply_is_logged_and_leagues_still_close(self):
        """A roster reply in an unknown shape used to raise AttributeError after payouts and skip end_leagues."""
        c = new_market()
        team_list = {"sports": [{"leagues": [{"teams": [{"team": {"id": str(i), "abbreviation": f"T{i}"}}
                                                        for i in range(32)]}]}]}
        replies = {"teams": team_list}

        def fake_get(url):
            return replies.get(url.rsplit("/", 1)[-1], {"season": "2026", "athletes": "none"})
        p, said = OddProject(), []
        with mock.patch.object(E, "_get", fake_get), \
                mock.patch.object(robot, "mirror_with_indexes", lambda project, season: (c, set(), None)), \
                mock.patch.object(robot, "push_schedule", lambda *a: 0), \
                mock.patch.object(N, "sync_schedule", lambda *a, **k: None), \
                mock.patch.object(N, "days_to_process", lambda *a: []):
            code = robot.run(p, "nfl-2026", E, eastern(2026, 9, 16, 4), log=said.append, rosters=True)
        self.assertEqual(code, 0)
        self.assertTrue(any(s.startswith("Teams not checked this run:") and "shape" in s for s in said), said)
        self.assertEqual(p.updates, [])
        self.assertEqual(p.rpcs[0], "end_leagues")
        self.assertEqual(p.rpcs[1], "award_all_achievements")
        self.assertIn("check_league", p.rpcs)
        self.assertEqual(p.rpcs[-1], "robot_finish")


class AchievementsNeverStopARun(unittest.TestCase):
    def test_a_failed_award_is_logged_and_the_run_goes_on(self):
        class Refuses(OddProject):
            def rpc(self, name, **args):
                if name == "award_all_achievements":
                    self.rpcs.append(name)
                    raise OnlineError("404: function not found")
                return super().rpc(name, **args)
        p, said = Refuses(), []
        with mock.patch.object(robot, "mirror_with_indexes", lambda project, season: (new_market(), set(), None)), \
                mock.patch.object(robot, "push_schedule", lambda *a: 0), \
                mock.patch.object(N, "sync_schedule", lambda *a, **k: None), \
                mock.patch.object(N, "days_to_process", lambda *a: []):
            code = robot.run(p, "nfl-2026", None, eastern(2026, 9, 16, 4), log=said.append)
        self.assertEqual(code, 0)
        self.assertTrue(any(s.startswith("Achievements not awarded this run:") for s in said), said)
        self.assertIn("check_league", p.rpcs)
        self.assertEqual(p.rpcs[-1], "robot_finish")

    def test_awards_in_batches_until_done(self):
        class Awards(OddProject):
            batches = [{"players": 4, "new": 3, "next": "u4"}, {"players": 3, "new": 0, "next": None}]

            def rpc(self, name, **args):
                super().rpc(name, **args)
                self.args = getattr(self, "args", []) + [args]
                return self.batches.pop(0)
        p, said = Awards(), []
        self.assertEqual(robot.award_achievements(p, said.append), {"players": 7, "new": 3})
        self.assertEqual(p.args, [{"p_after": None}, {"p_after": "u4"}])
        self.assertEqual(said, ["Achievements: 3 new across 7 player(s)."])


class SameRuleOnlineAndOffline(unittest.TestCase):
    def test_database_market_maker_rule_reads_the_same_team_column(self):
        """private.mm_out and ledger.current_team_game both key off athletes.team, kickoff passed, not processed,
        not postponed or canceled. If either changes, sync_teams may no longer close the market maker online.
        012 (index units) redefines it to close an index for any game of its sport; athletes keep the same rule."""
        folder = os.path.join(ROOT, "db", "migrations")
        sql = "".join(open(os.path.join(folder, f)).read() for f in sorted(os.listdir(folder)) if f.endswith(".sql"))
        bodies = re.findall(r"create (?:or replace )?function private\.mm_out\(.*?\$\$(.*?)\$\$", sql, re.S)
        flat = " ".join(bodies[-1].split())
        for part in ("x.index_group is not null or x.team in (g.home, g.away)", "g.kickoff <= t",
                     "g.processed_at is null", "g.status not in ('STATUS_POSTPONED', 'STATUS_CANCELED')"):
            self.assertIn(part, flat)
        self.assertEqual(len(bodies), 2, "mm_out is made in 004 and changed only by 012")


if __name__ == "__main__":
    unittest.main()
