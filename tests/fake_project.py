"""An in-memory stand-in for the Supabase project, just enough for engine/robot.py, so the robot's three-sport run
can be tested with no internet and no database. It follows db/migrations/005_robot.sql: robot_day refuses
dividends that don't match the holdings at record time (every holder paid, nobody else, cents within half a cent of
shares x per share), and a day already in is skipped.

It is not the database: the 1 December step runs the real robot against the TEST project (MILESTONE_3_PLAN.md).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from engine import ledger as L  # noqa: E402
from engine.online import OnlineError  # noqa: E402
from tools.upload_season import season_rows  # noqa: E402


class FakeProject:
    def __init__(self):
        self.seasons, self.athletes, self.groups, self.group_checks = {}, {}, {}, {}
        self.games, self.stat_lines, self.payouts, self.dividends = {}, [], [], []
        self.markets, self.holdings, self.status, self.calls = [], [], {}, []
        self.reports = {}   # (league, day, season) -> the robot's shared report

    # ---- Setting up

    def add_season(self, conn):
        """Upload a season from a save, the way tools/upload_season.py does."""
        sid, rows = season_rows(conn)
        self.seasons[sid] = rows["seasons"][0]
        for a in rows["athletes"]:
            self.athletes[a["id"]] = a
        self.groups[sid] = {g["name"]: g["multiplier"] for g in rows["groups"]}
        self.group_checks[sid] = []
        return sid

    def add_market(self, market_id, seasons, starts_on, ends_on):
        self.markets.append({"id": market_id, "seasons": list(seasons), "starts_on": starts_on, "ends_on": ends_on,
                             "closed_at": None})

    def hold(self, market_id, member_id, athlete_id, shares, since):
        """member_id has held shares of athlete_id (season:espn id) in market_id since the UTC text time since."""
        self.holdings.append((market_id, member_id, athlete_id, shares, since))

    # ---- What the robot calls

    def rpc(self, name, **a):
        self.calls.append(name)
        return getattr(self, "_" + name)(**a)

    def _robot_season(self, p_season):
        s = self.seasons.get(p_season)
        if s is None:
            return {"season": None}
        ath = [a for a in self.athletes.values() if a["season_id"] == p_season]
        games = sorted((g for g in self.games.values() if g["season_id"] == p_season),
                       key=lambda g: (g["kickoff"], g["id"]))
        return {
            "season": {**s, "rate": repr(s["rate"])},
            "athletes": [{k: (repr(v) if isinstance(v, float) else v) for k, v in a.items()} for a in ath],
            "groups": [{"name": n, "multiplier": repr(m)} for n, m in sorted(self.groups[p_season].items())],
            "group_checks": [{k: (repr(v) if isinstance(v, float) else v) for k, v in c.items()}
                             for c in self.group_checks[p_season]],
            "games": [{**g, "kickoff": g["kickoff"].replace("Z", "+00:00")} for g in games],
            "stat_lines": [{**s, "game_id": s["game_id"].split(":", 1)[1], "athlete_id": s["athlete_id"].split(":", 1)[1],
                            "points": repr(s["points"])}
                           for s in self.stat_lines if s["game_id"].startswith(p_season + ":")],
        }

    def _robot_sync_games(self, p_season, p_games):
        n = 0
        for r in p_games:
            gid = f"{p_season}:{r['espn_id']}"
            old = self.games.get(gid)
            if old and old["processed_at"]:
                continue
            new = {"id": gid, "season_id": p_season, "espn_id": r["espn_id"], "week": r["week"],
                   "kickoff": r["kickoff"], "day": r["day"], "home": r["home"], "away": r["away"], "playoff": False,
                   "status": r["status"], "processed_at": None, "set_aside_at": None}
            if old != new:
                self.games[gid] = new
                n += 1
        return n

    def _holders(self, p_season, p_day, rec):
        out = {}
        for m in self.markets:
            if p_season not in m["seasons"] or not m["starts_on"] <= p_day <= m["ends_on"]:
                continue
            for mk, member, aid, shares, since in self.holdings:
                if mk == m["id"] and aid.startswith(p_season + ":") and since < rec:
                    out[(mk, member, aid)] = out.get((mk, member, aid), 0) + shares
        return [{"market_id": k[0], "member_id": k[1], "athlete_id": k[2], "shares": v}
                for k, v in sorted(out.items()) if v]

    def _day_kickoffs(self, p_season, p_day):
        return {g["id"]: g["kickoff"] for g in self.games.values() if g["season_id"] == p_season and g["day"] == p_day}

    def _robot_game_holders(self, p_season, p_day):
        games = self._day_kickoffs(p_season, p_day)
        return {"games": games,
                "holders": [{"kickoff": k, **h} for k in sorted(set(games.values()))
                            for h in self._holders(p_season, p_day, L.kickoff_record_time(k))]}

    def _robot_day(self, p_season, p_day, p):
        games = sorted(p["games"])
        if not games or any(self.games.get(g, {}).get("day") != p_day or self.games[g]["season_id"] != p_season
                            for g in games):
            raise OnlineError(f"The games sent aren't all {p_season} games on {p_day}.")
        done = [g for g in games if self.games[g]["processed_at"]]
        if len(done) == len(games):
            return {"day": p_day, "skipped": True}
        if done:
            raise OnlineError(f"Some of the games sent for {p_day} are already processed.")
        if any(s["athlete_id"] not in self.athletes or s["game_id"] not in games for s in p["stat_lines"]):
            raise OnlineError("A stat line isn't for one of the day's games and the season's athletes.")
        per_share = {(x["game_id"], x["athlete_id"]): x["per_share"] for x in p["payouts"]}
        if any(v < 0 for v in per_share.values()):
            raise OnlineError("A per-share payout is below zero.")
        want = {}
        for (g, aid), ps in per_share.items():   # holders at each game's own kickoff
            for h in self._holders(p_season, p_day, L.kickoff_record_time(self.games[g]["kickoff"])):
                if aid == h["athlete_id"]:
                    want[(h["market_id"], g, aid, h["member_id"])] = (h["shares"], ps)
        sent = {(d["market_id"], d["game_id"], d["athlete_id"], d["member_id"]): d for d in p["dividends"]}
        bad = [k for k in set(want) | set(sent) if k not in want or k not in sent
               or sent[k]["shares"] != want[k][0]
               or abs(sent[k]["cents"] - want[k][0] * want[k][1] * 100) > 0.5 + 1e-6]
        if bad:
            raise OnlineError(f"Dividends don't match the holdings at record time: {sorted(bad)[:5]}")
        self.stat_lines += [json.loads(json.dumps(s)) for s in p["stat_lines"]]
        self.payouts += [dict(x) for x in p["payouts"]]
        self.dividends += [dict(d) for d in p["dividends"]]
        for a in p["athletes"]:
            self.athletes[a["id"]].update(team=a["team"], fair_value=a["fair_value"])
        for g in p["groups"]:
            self.groups[p_season][g["name"]] = g["multiplier"]
        self.group_checks[p_season] += [dict(c) for c in p["group_checks"]]
        for g in games:
            self.games[g]["processed_at"] = "2026-12-01T09:00:00+00:00"
        self.status.setdefault(p_season, {})["last_day"] = p_day
        paying = [m for m in self.markets if p_season in m["seasons"] and m["starts_on"] <= p_day <= m["ends_on"]]
        for m in paying:   # one report per league, day and sport (db/migrations/010_seasons_per_league.sql)
            self.reports[(m["id"], p_day, p_season)] = dict(p.get("report") or {})
        return {"day": p_day, "games": len(games), "dividend_cents": sum(d["cents"] for d in p["dividends"]),
                "fills": 0, "reports": len(paying)}

    def _end_leagues(self, p_today):
        return []

    def _check_league(self, p_market):
        return []

    def _robot_finish(self, p_season, p_stopped_on, p_reason):
        self.status.setdefault(p_season, {}).update(stopped_on=p_stopped_on, reason=p_reason)

    def select(self, table, **f):
        if table == "markets":
            season = f["seasons"][len("cs.{"):-1]
            return [{"id": m["id"]} for m in self.markets if season in m["seasons"]]
        ids = f["game_id"][len("in.("):-1].replace('"', "").split(",")
        return [dict(r) for r in getattr(self, table) if r["game_id"] in ids]
