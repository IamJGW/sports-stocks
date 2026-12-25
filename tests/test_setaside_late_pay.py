"""One NBA game set aside on a day with several games, and paid late: the real command (tools/nightly.py --online
--set-aside), the real NBA adapter and the real robot code (engine/robot.py), against an in-memory stand-in for the
database. No internet, no database, no key.

The schedule is made up: ten real box scores (tests/fixtures/real/) are given new ids and dates. On Wed 23 Dec the
UTAH game's team total says one rebound more than its players add to, as ESPN's did for UTAH at NY.

  a. the day's other games are paid once the bad one is set aside;
  b. later days are paid too;
  c. the bad game is paid once, to whoever held at its tip-off, on the first run after its numbers agree;
  d. index units and the weekly group re-check when it is paid late.

SetAsideProject follows the SQL of 001 (one row per key), 005 (robot_set_aside, robot_sync_games keeps the mark), 010
(robot_day), 012 (mm_out, robot_index_day) and 013 (index_problems). It is a copy in Python: the SQL itself, the
order-book sweep and check_league are not run here."""
import argparse
import copy
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from helpers import ROOT, utc
from adapters import espn_daily as D, espn_nba as B
from engine import ledger as L, robot
from engine.online import OnlineError
from fake_project import FakeProject
from test_real_night import load
from test_robot_three_sports import cents
from tools import index_groups as IG, nightly as CLI, seed_season as S

DAY = "2026-12-23"
UTAH = "53"                                      # box score 401910053: PHX and UTAH
ALL = [f"{n}" for n in range(51, 61)]
WEEK_10 = {"2026-12-23": ALL, "2026-12-25": ["51", "52", "56"], "2026-12-26": ["53", "57"]}   # UTAH plays the 26th too
WEEK_11 = {"2026-12-28": ["54", "55"], "2027-01-02": ["58", "59", "60"]}
NIGHTS = {**WEEK_10, **WEEK_11}
SCORING = json.load(open(os.path.join(ROOT, "config", "economy.json")))["sports"]["NBA"]["scoring"]


def espn_id(day, box):
    return day.replace("-", "")[2:] + box


class SetAsideProject(FakeProject):
    """FakeProject plus what this story needs from the database. Every robot_day is all or nothing, as in SQL."""

    TABLES = ("athletes", "groups", "group_checks", "games", "stat_lines", "payouts", "dividends", "status", "reports",
              "fair_values", "index_updates", "index_weights")

    def __init__(self):
        super().__init__()
        self.fair_values, self.index_updates, self.index_weights, self.paid_days = {}, {}, {}, []

    # 005: robot_set_aside
    def _robot_set_aside(self, p_game, p_reason):
        if not (p_reason or "").strip():
            raise OnlineError("Give a reason for setting the game aside.")
        g = self.games.get(p_game)
        if not g or g["processed_at"]:
            raise OnlineError(f"No unprocessed game {p_game}.")
        g["set_aside_at"], g["set_aside_reason"] = "2026-12-24T15:00:00+00:00", p_reason

    # 005: robot_sync_games never touches the set-aside columns (the plain fake would clear them)
    def _robot_sync_games(self, p_season, p_games):
        marks = {i: {k: g[k] for k in ("set_aside_at", "set_aside_reason") if k in g} for i, g in self.games.items()}
        n = super()._robot_sync_games(p_season, p_games)
        for i, m in marks.items():
            self.games[i].update(m)
        return n

    def _award_all_achievements(self, p_after):
        return {"players": 0, "new": 0, "next": None}

    # 012: robot_list_indexes, robot_season, mm_out
    def indexes(self, season):
        return [a for a in self.athletes.values() if a["season_id"] == season and a.get("index_group")]

    def members(self, season, teams):
        return [a for a in self.athletes.values()
                if a["season_id"] == season and not a.get("index_group") and a["team"] in teams]

    def _robot_list_indexes(self, p_season):
        n = 0
        for gid, sport, kind, code, name, teams, _ in IG.groups():
            i = f"{p_season}:ix-{gid.replace(':', '-')}"
            mem = self.members(p_season, teams)
            if sport != self.seasons[p_season]["sport"] or i in self.athletes or not mem \
                    or (kind == "team" and len(mem) < 4):
                continue
            self.athletes[i] = {"id": i, "season_id": p_season, "espn_id": i.split(":", 1)[1], "ticker": f"{code}.{sport}",
                                "name": name, "team": "INDEX", "grp": "INDEX", "fair_value": 100.0, "index_group": gid,
                                "teams": teams}
            self.index_updates[i] = [{"day": None, "nav": 100.0}]
            self.index_weights[i] = [{a["id"]: 100.0 / (len(mem) * a["fair_value"]) for a in mem}]
            n += 1
        return n

    def _robot_season(self, p_season):
        every = self.athletes
        self.athletes = {k: a for k, a in every.items() if not a.get("index_group")}
        try:
            d = super()._robot_season(p_season)
        finally:
            self.athletes = every
        d["indexes"] = [{"id": x["id"], "ticker": x["ticker"], "name": x["name"], "teams": x["teams"],
                         "nav": repr(x["fair_value"]),
                         "weights": {a.split(":", 1)[1]: repr(w) for a, w in self.index_weights[x["id"]][-1].items()}}
                        for x in self.indexes(p_season)]
        return d

    def mm_out(self, athlete, now):
        x = self.athletes[athlete]
        return any(g["season_id"] == x["season_id"] and (x.get("index_group") or x["team"] in (g["home"], g["away"]))
                   and g["kickoff"] <= now and not g["processed_at"] for g in self.games.values())

    # 010: robot_day with 001's keys; 012 and 013: robot_index_day
    def _robot_index_day(self, p_season, p_day, p):
        before = {t: copy.deepcopy(getattr(self, t)) for t in self.TABLES}
        try:
            v = super()._robot_day(p_season=p_season, p_day=p_day, p=p)
            if v.get("skipped"):
                return v
            for table, key in (("stat_lines", ("game_id", "athlete_id")), ("payouts", ("game_id", "athlete_id")),
                               ("dividends", ("market_id", "game_id", "athlete_id", "member_id"))):
                keys = [tuple(r[k] for k in key) for r in getattr(self, table)]
                if len(keys) != len(set(keys)):
                    raise OnlineError(f"duplicate key in {table}")
            keys = [(c["week"], c["grp"]) for c in self.group_checks[p_season]]
            if len(keys) != len(set(keys)):
                raise OnlineError("duplicate key in group_checks")
            for f in p["fair_values"]:
                self.fair_values[(p_day, f["athlete_id"])] = f["fair_value"]   # on conflict do update
            last = before["status"].get(p_season, {}).get("last_day")
            self.status[p_season]["last_day"] = max(p_day, last or p_day)      # greatest(...)
            self._check_indexes(p_season, p)
        except Exception:
            for t, was in before.items():
                setattr(self, t, was)
            raise
        self.paid_days.append((p_day, sorted(p["games"])))
        return v

    def _check_indexes(self, season, p):
        near = lambda a, b: abs(a - b) <= 1e-9 * max(1.0, abs(b))  # noqa: E731
        sent, pays = {}, {}
        for r in p["index_weights"]:
            sent.setdefault(r["index_id"], {})[r["athlete_id"]] = r["shares_per_unit"]
        for r in self.payouts:
            if r["game_id"] in p["games"]:
                pays.setdefault(r["game_id"], {})[r["athlete_id"]] = r["per_share"]
        for x in self.indexes(season):
            i, nav, prev = x["id"], x["fair_value"], self.index_weights[x["id"]][-1]
            want = sum(w * self.athletes[a]["fair_value"] for a, w in prev.items()) if prev \
                else self.index_updates[i][-1]["nav"]
            if not near(nav, want):
                raise OnlineError(f"NAV of {i}: stored {nav}, the weights give {want}")
            for g, per in pays.items():
                want = sum(w * per.get(a, 0) for a, w in prev.items())
                if not near(per.get(i, 0), want) or per.get(i) == 0 or (want > 0 and i not in per):
                    raise OnlineError(f"dividend of {i} in {g}: sent {per.get(i)}, the weights give {want}")
            new, mem = sent.get(i, {}), self.members(season, x["teams"])
            if set(new) != {a["id"] for a in mem}:
                raise OnlineError(f"weights of {i} aren't its members'")
            share = {a: w * self.athletes[a]["fair_value"] / nav for a, w in new.items()}
            cap = max(0.25, 1 / len(mem)) if mem else 1
            free = [new[a] for a in new if share[a] < cap * (1 - 1e-9)]
            if mem and (not near(sum(share.values()), 1) or max(share.values()) > cap * (1 + 1e-9)
                        or (free and max(free) - min(free) > 1e-9 * max(free))):
                raise OnlineError(f"weights of {i} break the capped fair-value rule")
            if free and any(max(free) * self.athletes[a]["fair_value"] / nav < cap * (1 - 1e-9)
                            for a in new if share[a] >= cap * (1 - 1e-9)):
                raise OnlineError(f"weights of {i}: a member held at the cap is under it")
            self.index_updates[i].append({"day": None, "nav": nav})
            self.index_weights[i].append(new)


class Story:
    """One database, one feed and the friends' holdings; `broken` starts with UTAH's 23 Dec team total one too high."""

    def __init__(self, broken=True):
        self.tmp = tempfile.mkdtemp()
        self.p = SetAsideProject()
        self.sid = self.p.add_season(S.build_save("NBA", ":memory:", used=set()))
        self.p.add_market("league", [self.sid], "2026-09-01", "2027-04-30")
        self.p._robot_list_indexes(self.sid)
        self.log = []
        self.feed = D.DailyFeed("nba", "x", B.SEASON, B.WEEK1, len(B.WEEKS), B.TEAMS, B.parse_game, B.has_player_stats)
        self.feed.cache = os.path.join(self.tmp, "nba")
        os.makedirs(self.feed.cache)
        self.box, self.kick = {}, {}
        board = load("nba_scoreboard_20261129.json.gz")
        events = {e["id"]: e for e in board["events"]}
        for week, nights in ((10, WEEK_10), (11, WEEK_11)):
            out = []
            for day, boxes in nights.items():
                shift = datetime.fromisoformat(day) - datetime(2026, 11, 29)
                for b in boxes:
                    raw, gid = load(f"nba_game_4019100{b}.json.gz"), espn_id(day, b)
                    comp = raw["header"]["competitions"][0]
                    when = datetime.strptime(comp["date"], "%Y-%m-%dT%H:%MZ") + shift
                    comp["date"] = when.strftime("%Y-%m-%dT%H:%MZ")
                    raw["header"]["id"] = gid
                    e = copy.deepcopy(events[f"4019100{b}"])
                    e["id"] = gid
                    e["date"] = e["competitions"][0]["date"] = comp["date"]
                    out.append(e)
                    self.box[gid], self.kick[gid] = raw, when.strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.save(gid, raw)
            D._write_gz(os.path.join(self.feed.cache, f"schedule_week{week:02d}.json.gz"), {**board, "events": out})
        self.bad = espn_id(DAY, UTAH)
        self.bad_id = f"{self.sid}:{self.bad}"
        if broken:
            raw = copy.deepcopy(self.box[self.bad])
            sec = [t for t in raw["boxscore"]["players"] if t["team"]["abbreviation"] == "UTAH"][0]["statistics"][0]
            i = sec["keys"].index("rebounds")
            sec["totals"][i] = str(int(sec["totals"][i]) + 1)
            self.save(self.bad, raw)
        self.lines = {g: B.parse_game(r)["lines"] for g, r in self.box.items()}
        self.friends()

    def save(self, gid, raw):
        D._write_gz(os.path.join(self.feed.cache, f"game_{gid}.json.gz"), raw)

    def points(self, gid, aid):
        return round(sum(self.lines[gid][aid].get(k, 0) * w for k, w in SCORING.items()), 2)

    def star(self, gid, team):
        """The listed athlete of the team with the most fantasy points in the game."""
        return max((a for a, x in self.lines[gid].items() if x["team"] == team and f"{self.sid}:{a}" in self.p.athletes),
                   key=lambda a: self.points(gid, a))

    def friends(self):
        hold = lambda who, aid, n, at: self.p.hold("league", who, f"{self.sid}:{aid}", n, at)  # noqa: E731
        early, tip = "2026-12-01T12:00:00Z", L.parse_utc(self.kick[self.bad])
        before, after = L.utc_text(tip - timedelta(minutes=1)), L.utc_text(tip + timedelta(minutes=1))
        self.utah = self.star(self.bad, "UTAH")
        self.other = self.star(espn_id(DAY, "52"), "SA")
        conf = [x for x in self.p.indexes(self.sid) if "UTAH" in x["teams"] and x["index_group"].count(":") == 1]
        self.unit = max(conf, key=lambda x: len(x["teams"]))["espn_id"]       # UTAH's conference
        for aid in (self.utah, self.unit):
            hold("ann", aid, 100, early)                                      # held throughout: paid
            hold("bob", aid, 7, before)                                       # bought a minute before tip-off: paid
            hold("cat", aid, 40, early), hold("cat", aid, -40, after)         # sold after tip-off: still paid
            hold("dan", aid, 25, early), hold("dan", aid, -25, before)        # sold before tip-off: not paid
            hold("eve", aid, 60, after)                                       # bought after tip-off: not paid
        hold("ann", self.other, 30, early)

    def run(self, day, hour=14):
        y, m, d = (int(x) for x in day.split("-"))
        return robot.run_all(self.p, [self.sid], utc(y, m, d, hour), offline=True, quiet=True, log=self.log.append,
                             feed_for=lambda _: (self.feed, range(10, 12)))

    def set_aside(self, reason="ESPN UTAH rebounds: one too many"):
        """The command itself, with this stand-in where Project would open the live database."""
        args = argparse.Namespace(target="live", season=None, set_aside=self.bad_id, reason=reason, as_of=None,
                                  offline=True, quiet=True)
        with mock.patch.object(CLI, "Project", lambda target: self.p):
            return CLI.main_online(args)

    def fix(self):
        self.save(self.bad, self.box[self.bad])

    def processed(self, day):
        return {b for b in NIGHTS[day] if self.p.games[f"{self.sid}:{espn_id(day, b)}"]["processed_at"]}

    def paid(self, gid, aid):
        return {d["member_id"]: d["cents"] for d in self.p.dividends
                if d["game_id"] == f"{self.sid}:{gid}" and d["athlete_id"] == f"{self.sid}:{aid}"}

    def athlete_dividends(self):
        return {(d["member_id"], d["game_id"], d["athlete_id"]): (d["shares"], d["cents"]) for d in self.p.dividends
                if ":ix-" not in d["athlete_id"]}

    def multipliers(self):
        return dict(self.p.groups[self.sid])

    def checked(self):
        return [c["week"] for c in self.p.group_checks[self.sid]]


class SetAsideLatePay(unittest.TestCase):
    def story(self, **kw):
        s = Story(**kw)
        self.addCleanup(shutil.rmtree, s.tmp, True)
        return s

    def ok(self, s, day, code=0, hour=14):
        self.assertEqual(s.run(day, hour), code, "\n".join(s.log[-8:]))

    def aside(self):
        """The morning of 24 Dec: the run stops, the game is set aside, the next run goes."""
        s = self.story()
        self.ok(s, "2026-12-24", code=1)
        self.assertEqual(s.p.dividends, [])                                   # one bad game holds the whole day
        self.assertIn("UTAH reb: athletes add to", s.p.status[s.sid]["reason"])
        self.assertEqual(s.set_aside(), 0)
        self.ok(s, "2026-12-24", hour=16)
        return s

    def test_a_the_other_games_are_paid(self):
        s = self.aside()
        self.assertEqual(s.processed(DAY), set(ALL) - {UTAH})
        gid = espn_id(DAY, "52")
        self.assertEqual(s.paid(gid, s.other), {"ann": cents(30, s.points(gid, s.other), s.p.seasons[s.sid]["rate"])})
        self.assertGreater(s.paid(gid, s.other)["ann"], 0)
        self.assertEqual(s.paid(s.bad, s.utah), {})
        self.assertIsNone(s.p.status[s.sid]["reason"])
        before = copy.deepcopy(s.p.dividends)
        self.ok(s, "2026-12-24", hour=18)                                      # again: nothing changes
        self.assertEqual(s.p.dividends, before)
        self.assertTrue(any("only set-aside games left" in x for x in s.log))
        # Still closed: UTAH, PHX and every NBA index. Open again: the other teams.
        now = "2026-12-24T18:00:00Z"
        closed = {a["team"] for a in s.p.athletes.values() if s.p.mm_out(a["id"], now)}
        self.assertEqual(closed, {"UTAH", "PHX", "INDEX"})
        self.assertTrue(all(s.p.mm_out(x["id"], now) for x in s.p.indexes(s.sid)))

    def test_b_later_days_are_paid(self):
        s = self.aside()
        self.ok(s, "2026-12-26")
        self.assertEqual(s.processed("2026-12-25"), set(NIGHTS["2026-12-25"]))
        self.ok(s, "2026-12-27")
        self.assertEqual(s.processed("2026-12-26"), set(NIGHTS["2026-12-26"]))  # UTAH's own next game too
        self.assertEqual(set(s.paid(espn_id("2026-12-26", UTAH), s.utah)), {"ann", "bob", "eve"})
        self.assertNotIn(UTAH, s.processed(DAY))
        self.assertEqual(s.p.status[s.sid]["last_day"], "2026-12-26")

    def test_c_paid_once_to_the_holders_at_tip_off(self):
        s = self.aside()
        self.ok(s, "2026-12-27")
        s.fix()
        self.ok(s, "2026-12-28")
        pts, rate = s.points(s.bad, s.utah), s.p.seasons[s.sid]["rate"]
        want = {who: cents(n, pts, rate) for who, n in (("ann", 100), ("bob", 7), ("cat", 40))}
        self.assertEqual(s.paid(s.bad, s.utah), want)
        after = copy.deepcopy((s.p.dividends, s.p.payouts))
        for day in ("2026-12-28", "2026-12-29", "2027-01-04", "2027-01-05"):
            self.ok(s, day, hour=20)
        games = [g for _, gs in s.p.paid_days for g in gs]
        self.assertEqual(len(games), len(set(games)))
        self.assertEqual(len(games), sum(len(x) for x in NIGHTS.values()))
        self.assertEqual(s.p.dividends[:len(after[0])], after[0])
        self.assertEqual(s.p.payouts[:len(after[1])], after[1])
        self.assertEqual(s.p.status[s.sid]["last_day"], "2027-01-02")           # the late day never moves it back
        with self.assertRaises(OnlineError):                                   # and it can't be set aside once paid
            s.p.rpc("robot_set_aside", p_game=s.bad_id, p_reason="again")
        # The same friends are owed the same cents for every athlete as if ESPN had been right all along.
        clean = self.story(broken=False)
        for day in ("2026-12-24", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2027-01-04"):
            self.ok(clean, day)
        self.assertEqual(s.athlete_dividends(), clean.athlete_dividends())

    def test_c_fixed_before_the_next_run_pays_with_the_rest(self):
        s = self.story()
        self.ok(s, "2026-12-24", code=1)
        s.set_aside()
        s.fix()
        self.ok(s, "2026-12-24", hour=16)
        self.assertEqual(s.processed(DAY), set(ALL))
        self.assertEqual(len(s.p.paid_days), 1)

    def test_d_index_units_paid_late_use_the_later_weights(self):
        s = self.aside()
        ix = f"{s.sid}:{s.unit}"
        at_tip = s.p.index_weights[ix][0]                                      # what a unit held when the game was played
        self.ok(s, "2026-12-27")
        now = s.p.index_weights[ix][-1]
        nav_updates = len(s.p.index_updates[ix])
        self.assertEqual(nav_updates, 4)                                       # listing, then 23, 25 and 26 Dec
        s.fix()
        self.ok(s, "2026-12-28")
        per = {p["athlete_id"]: p["per_share"] for p in s.p.payouts if p["game_id"] == s.bad_id}
        unit = lambda w: sum(n * per.get(a, 0) for a, n in w.items())  # noqa: E731
        self.assertAlmostEqual(per[ix], unit(now), places=12)
        self.assertNotAlmostEqual(per[ix], unit(at_tip), places=6)
        self.assertEqual(s.paid(s.bad, s.unit), {who: int(round(n * per[ix] * 100, 6) + 0.5)
                                                 for who, n in (("ann", 100), ("bob", 7), ("cat", 40))})
        self.assertEqual(len(s.p.index_updates[ix]), nav_updates + 1)
        self.assertFalse(s.p.mm_out(ix, "2026-12-28T14:00:00Z"))               # the indexes open again
        print(f"\n  index {s.unit}: ${per[ix]:.4f} a unit paid late, ${unit(at_tip):.4f} at the weights of tip-off")

    def test_d_recheck_waits_and_matches_when_paid_before_the_next_week_ends(self):
        s, clean = self.aside(), self.story(broken=False)
        self.ok(clean, "2026-12-24")
        for day in ("2026-12-26", "2026-12-27"):
            self.ok(s, day), self.ok(clean, day)
        self.assertEqual((s.checked(), clean.checked()), ([], [10]))           # week 10 waits for the game
        self.ok(s, "2026-12-29"), self.ok(clean, "2026-12-29")
        self.assertEqual(s.checked(), [])
        s.fix()
        for day in ("2026-12-30", "2027-01-04"):
            self.ok(s, day), self.ok(clean, day)
        self.assertEqual(s.checked(), [10, 11])
        for g, m in clean.multipliers().items():
            self.assertAlmostEqual(s.multipliers()[g], m, places=12)
        for a, x in clean.p.athletes.items():
            if ":ix-" not in a:
                self.assertAlmostEqual(s.p.athletes[a]["fair_value"], x["fair_value"], places=9)

    def test_d_recheck_out_of_order_when_paid_after_the_next_week_ends(self):
        """The note's warning (AUDIT-2026-12-03.md, open question 1): records what happens, not what should."""
        s, clean = self.aside(), self.story(broken=False)
        self.ok(clean, "2026-12-24")
        for day in ("2026-12-26", "2026-12-27", "2026-12-29", "2027-01-04"):
            self.ok(s, day), self.ok(clean, day)
        self.assertEqual(s.checked(), [11])
        s.fix()
        self.ok(s, "2027-01-05"), self.ok(clean, "2027-01-05")
        self.assertEqual((s.checked(), clean.checked()), ([11, 10], [10, 11]))
        self.assertNotEqual(s.multipliers(), clean.multipliers())
        a = f"{s.sid}:{s.utah}"
        print(f"\n  multipliers: out of order {s.multipliers()}, in order {clean.multipliers()}; "
              f"{s.p.athletes[a]['name']} ${s.p.athletes[a]['fair_value']:.4f} against "
              f"${clean.p.athletes[a]['fair_value']:.4f}")

    def test_e_paying_late_rewrites_that_days_report_and_prices(self):
        """Records a side effect: robot_day replaces the report and fair values already stored for the late game's day
        (010: both are 'on conflict do update'). The money is right; the page for 23 Dec then shows one game."""
        s = self.aside()
        key, a = ("league", DAY, s.sid), f"{s.sid}:{s.other}"
        self.assertEqual(len(s.p.reports[key]["games"]), 9)
        was = s.p.fair_values[(DAY, a)]
        self.ok(s, "2026-12-27")
        s.fix()
        self.ok(s, "2026-12-28")
        self.assertEqual(len(s.p.reports[key]["games"]), 1)
        self.assertNotEqual(s.p.fair_values[(DAY, a)], was)
        self.assertEqual(s.p.fair_values[(DAY, a)], s.p.athletes[a]["fair_value"])

    def test_the_mark_needs_a_reason_and_a_real_game(self):
        s = self.story()
        self.ok(s, "2026-12-24", code=1)
        self.assertEqual(s.set_aside(reason=" "), 1)
        self.assertIsNone(s.p.games[s.bad_id]["set_aside_at"])


if __name__ == "__main__":
    unittest.main()
