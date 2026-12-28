"""One bad box score holds only its own game (engine/robot.py to_hold, held_lines; config/online.json hold_bad_games), and
a person can later pay it as it stands (tools/nightly.py --pay-as-is). Offline: test_setaside_late_pay's story, first on the
in-memory stand-in, then (when pgserver and psycopg are there) the same tests on the project's own SQL."""
import argparse
import copy
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT  # noqa: E402,F401
import test_setaside_late_pay as T  # noqa: E402
import test_setaside_real_sql as Q  # noqa: E402
from engine import robot  # noqa: E402
from engine.online import OnlineError  # noqa: E402

NEXT = "2026-12-24"                      # the morning after DAY


class Holds:
    """Every test here runs on both databases (the subclasses give the story)."""
    hold = True

    def story(self, **kw):
        s = self.make(**kw)
        self.addCleanup(shutil.rmtree, s.tmp, True)
        return s

    def go(self, s, day, code, hour=14, small=()):
        s.log.clear()
        y, m, d = (int(x) for x in day.split("-"))
        got = robot.run_all(s.p, [s.sid], T.utc(y, m, d, hour), offline=True, quiet=True, log=s.log.append,
                            feed_for=lambda _: (s.feed, range(10, 12)), hold_bad=self.hold, off_by_one=small)
        self.assertEqual(got, code, "\n".join(s.log[-10:]))
        return "\n".join(s.log)

    def money(self, s):
        """Every athlete dividend; index units are left out (a late game pays them on later weights, by cents)."""
        return sorted((str(d["member_id"]), d["game_id"], d["athlete_id"], d["shares"], d["cents"])
                      for d in s.p.dividends if ":ix-" not in d["athlete_id"])

    def total_off(self, s, gid, by=1, final=True):
        """Break one more game: a team total that is off, or a game still being played."""
        raw = copy.deepcopy(s.box[gid])
        if final:
            sec = raw["boxscore"]["players"][0]["statistics"][0]
            i = sec["keys"].index("rebounds")
            sec["totals"][i] = str(int(sec["totals"][i]) + by)
        else:
            raw["header"]["competitions"][0]["status"]["type"].update(name="STATUS_IN_PROGRESS", completed=False)
        s.save(gid, raw)

    def rest(self, s):
        return [T.espn_id(T.DAY, b) for b in T.NIGHTS[T.DAY] if T.espn_id(T.DAY, b) != s.bad]

    def test_only_the_bad_game_waits_and_the_run_says_so(self):
        s = self.story()
        log = self.go(s, NEXT, code=1)                                                  # red once: GitHub emails
        self.assertEqual({g for g in T.NIGHTS[T.DAY] if g not in s.processed(T.DAY)}, {T.UTAH})
        self.assertIn("NEWLY HELD: ", log)
        self.assertIn("UTAH reb: athletes add to", log)
        g = s.p.games[s.bad_id]
        self.assertTrue(g["set_aside_at"] and not g["processed_at"])
        self.assertEqual(s.paid(s.bad, s.utah), {})
        log = self.go(s, NEXT, code=0, hour=16)                                         # then green, with a reminder
        self.assertIn("STILL HELD: ", log)
        self.assertNotIn("NEWLY", log)

    def test_same_payouts_as_a_night_with_nothing_wrong(self):
        a, b = self.story(), self.story(broken=False)
        self.go(b, NEXT, code=0)
        self.go(a, NEXT, code=1)
        waiting = [x for x in self.money(b) if x[1] == b.bad_id]
        self.assertTrue(waiting)
        key = lambda rows: sorted(r[1:] for r in rows)  # noqa: E731  (the real SQL makes new member ids each time)
        self.assertEqual(key(self.money(a)), key(x for x in self.money(b) if x[1] != b.bad_id))
        a.fix()                                                                         # ESPN corrects it
        self.go(a, NEXT, code=0, hour=16)
        self.assertEqual(key(self.money(a)), key(self.money(b)))
        self.go(a, NEXT, code=0, hour=17)                                               # and never twice
        self.assertEqual(key(self.money(a)), key(self.money(b)))

    def test_later_days_pay_and_five_days_is_too_long(self):
        s = self.story()
        self.go(s, NEXT, code=1)
        self.go(s, "2026-12-27", code=0)
        self.assertTrue(all(s.processed(d) == set(T.NIGHTS[d]) for d in T.NIGHTS if T.DAY < d < "2026-12-27"))
        self.assertIn("It has waited 5 days: ask Justin", self.go(s, "2026-12-28", code=1))

    def test_a_game_not_final_still_stops_the_day(self):
        s = self.story()
        self.total_off(s, self.rest(s)[0], final=False)
        log = self.go(s, NEXT, code=1)
        self.assertIn("Stopped at " + T.DAY, log)
        self.assertEqual((s.p.dividends, s.processed(T.DAY)), ([], set()))
        self.assertFalse(s.p.games[s.bad_id]["set_aside_at"])

    def test_too_many_bad_games_stops_the_day(self):
        s = self.story()
        with mock.patch.object(robot, "MAX_HELD", 1):
            self.total_off(s, self.rest(s)[0])
            self.assertIn("Stopped at " + T.DAY, self.go(s, NEXT, code=1))
        self.assertEqual((s.p.dividends, s.processed(T.DAY)), ([], set()))
        self.assertFalse(any(g["set_aside_at"] for g in s.p.games.values()))
        self.go(s, NEXT, code=1, hour=15)                                               # two is inside the real limit
        self.assertEqual(len(T.NIGHTS[T.DAY]) - len(s.processed(T.DAY)), 2)

    def test_the_mark_fails_so_nothing_is_paid(self):
        s = self.story()
        real = s.p.rpc

        def rpc(name, **a):
            if name == "robot_set_aside":
                raise OnlineError("no answer")
            return real(name, **a)
        with mock.patch.object(s.p, "rpc", rpc):
            self.go(s, NEXT, code=1)
        self.assertEqual((s.p.dividends, s.processed(T.DAY)), ([], set()))

    def test_switched_off_it_stops_as_before(self):
        s = self.story()
        self.hold = False
        self.assertIn("Stopped at " + T.DAY, self.go(s, NEXT, code=1))
        self.assertEqual((s.p.dividends, s.processed(T.DAY)), ([], set()))
        self.assertFalse(s.p.games[s.bad_id]["set_aside_at"])

    def held_on_day(self, s):
        return {g for g in s.p.games if s.p.games[g]["set_aside_at"]}

    def test_off_by_one_is_paid_that_night(self):
        a, b = self.story(), self.story(broken=False)
        self.go(b, NEXT, code=0, small=["NBA"])
        log = self.go(a, NEXT, code=0, small=["NBA"])                                   # green: nothing waits
        self.assertIn("PAID AS IT STANDS (2026-12-23): ", log)
        self.assertNotIn("HELD", log)
        self.assertEqual((a.processed(T.DAY), self.held_on_day(a)), (set(T.NIGHTS[T.DAY]), set()))
        key = lambda s: sorted((d["game_id"], d["athlete_id"], d["shares"], d["cents"]) for d in s.p.dividends)  # noqa: E731
        self.assertEqual(key(a), key(b))                                                # index units too
        a.fix()
        self.go(a, NEXT, code=0, hour=16, small=["NBA"])                                # a later correction changes nothing
        self.assertEqual(key(a), key(b))

    def test_off_by_one_the_other_way(self):
        s = self.story(broken=False)
        self.total_off(s, s.bad, by=-1)
        self.go(s, NEXT, code=0, small=["NBA"])
        self.assertEqual(s.processed(T.DAY), set(T.NIGHTS[T.DAY]))

    def test_anything_bigger_or_other_is_still_held(self):
        def two_stats(raw):
            sec = raw["boxscore"]["players"][0]["statistics"][0]
            for k in ("assists", "steals"):
                i = sec["keys"].index(k)
                sec["totals"][i] = str(int(sec["totals"][i]) + 1)

        def both_teams(raw):
            for t in raw["boxscore"]["players"]:
                sec = t["statistics"][0]
                i = sec["keys"].index("steals")
                sec["totals"][i] = str(int(sec["totals"][i]) + 1)

        def no_totals(raw):
            raw["boxscore"]["players"][0]["statistics"][0]["totals"] = []

        def score(raw):
            c = raw["header"]["competitions"][0]["competitors"][0]
            c["score"] = str(int(c["score"]) + 1)

        def missing_player(raw):
            rows = raw["boxscore"]["players"][0]["statistics"][0]["athletes"]
            del rows[max(range(len(rows)), key=lambda i: len(rows[i].get("stats") or []))]
        for name, bend in (("by two", None), ("two stats", two_stats), ("both teams", both_teams), ("no totals", no_totals),
                           ("final score", score), ("missing player", missing_player)):
            with self.subTest(name):
                s = self.story(broken=False)
                if bend is None:
                    self.total_off(s, s.bad, by=2)
                else:
                    raw = copy.deepcopy(s.box[s.bad])
                    bend(raw)
                    s.save(s.bad, raw)
                self.assertIn("NEWLY HELD", self.go(s, NEXT, code=1, small=["NBA"]))
                self.assertEqual(self.held_on_day(s), {s.bad_id})
                self.assertEqual(len(T.NIGHTS[T.DAY]) - len(s.processed(T.DAY)), 1)

    def test_another_sports_rule_or_too_many_at_once(self):
        s = self.story()
        self.assertIn("NEWLY HELD", self.go(s, NEXT, code=1, small=["NFL"]))
        s = self.story()
        for gid in self.rest(s)[:3]:
            self.total_off(s, gid)                                                      # four in one night
        self.assertIn("Stopped at " + T.DAY, self.go(s, NEXT, code=1, small=["NBA"]))
        self.assertEqual((s.p.dividends, s.processed(T.DAY), self.held_on_day(s)), ([], set(), set()))

    def test_a_held_game_that_comes_within_one_is_paid(self):
        s = self.story()
        self.total_off(s, s.bad, by=2)
        self.go(s, NEXT, code=1, small=["NBA"])
        self.total_off(s, s.bad, by=1)
        self.go(s, NEXT, code=0, hour=16, small=["NBA"])
        self.assertTrue(s.p.games[s.bad_id]["processed_at"])

    def as_is(self, s, problem, reason="Justin said yes"):
        args = argparse.Namespace(target="live", season=None, set_aside=None, reason=reason, as_of="2026-12-29",
                                  offline=True, quiet=True, pay_as_is=s.bad_id, problem=problem)
        run = robot.run_all
        with mock.patch.object(T.CLI, "Project", lambda target: s.p), mock.patch.object(
                T.CLI.robot, "run_all", lambda *a, **k: run(*a, **k, log=s.log.append,
                                                            feed_for=lambda _: (s.feed, range(10, 12)))):
            return T.CLI.main_online(args)

    def test_a_person_can_pay_it_as_it_stands(self):
        s = self.story()
        self.total_off(s, s.bad, by=2)                                                  # the real config pays an off-by-one
        self.go(s, NEXT, code=1)
        found, = [x for x in s.log if "NEWLY HELD" in x]
        problem = found.split("). ")[1].split(". Only this")[0]
        self.assertEqual(self.as_is(s, problem, reason=""), 1)                          # no reason
        self.assertEqual(self.as_is(s, problem.replace("add to ", "add to 9")), 1)      # not what ESPN says now
        self.assertFalse(s.p.games[s.bad_id]["processed_at"])
        self.assertEqual(self.as_is(s, problem), 0)
        self.assertTrue(s.p.games[s.bad_id]["processed_at"])
        self.assertTrue(s.paid(s.bad, s.utah))
        before = self.money(s)
        self.assertEqual(self.as_is(s, problem), 1)                                     # already paid
        self.assertEqual(self.money(s), before)


class OnTheStandIn(Holds, unittest.TestCase):
    def make(self, **kw):
        s = T.Story(**kw)
        select = s.p.select
        s.p.select = lambda table, **f: ([copy.deepcopy(g) for g in [s.p.games.get(f["id"][3:])] if g]
                                         if table == "games" else select(table, **f))
        return s


class OnRealSql(Holds, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Q.setUpModule()

    @classmethod
    def tearDownClass(cls):
        Q.tearDownModule()

    def make(self, **kw):
        s = Q.SqlStory(**kw)
        self.addCleanup(s.p.c.close)
        return s


if __name__ == "__main__":
    unittest.main()
