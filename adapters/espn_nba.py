"""ESPN's public NBA feed: the only file that knows what an NBA box score looks like.

Stat line: {"athlete_id", "name", "team", "min", "pts", "reb", "ast", "stl", "blk", "tov", "fg3m", "dbl_dbl", "tpl_dbl"}
(the scoring keys are the economy's NBA Scoring weights; fg3m, dbl_dbl and tpl_dbl weigh 0 today but are kept so a
lever change in the workbook needs no code).

Checks before paying (any failure is a problem and nothing is paid that day):
  - each athlete's points = 2 x field goals + threes + free throws, and rebounds = offensive + defensive;
  - the athletes' rows add up to the team totals for every counted stat;
  - the athletes' points add up to the team's score in the header;
  - every number is in a believable range.
CHECK ON 1 DEC against a real box score (MILESTONE_3_PLAN.md): column names, and whether ESPN's team totals for
rebounds and turnovers include team (non-player) ones.
"""
from datetime import date

from .espn_daily import DailyFeed, FeedError, header, key_index, made_attempted, minutes, num  # noqa: F401

SEASON = 2027          # ESPN names a season by the year it ends: 2027 is 2026-27
WEEK1 = date(2026, 10, 19)   # the Monday of opening week: opening night is Tue 20 Oct 2026 (checked 1 Dec)
SCHEDULE_WEEKS = 27    # through Sunday 25 April 2027, past the last regular-season day
TEAMS = ("ATL", "BKN", "BOS", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GS", "HOU", "IND", "LAC", "LAL", "MEM",
         "MIA", "MIL", "MIN", "NO", "NY", "OKC", "ORL", "PHI", "PHX", "POR", "SA", "SAC", "TOR", "UTAH", "WSH")
STAT_KEYS = ("pts", "reb", "ast", "stl", "blk", "tov", "fg3m", "dbl_dbl", "tpl_dbl")

COLUMNS = {
    "min": ("minutes",), "fg": ("fieldGoalsMade-fieldGoalsAttempted",),
    "fg3": ("threePointFieldGoalsMade-threePointFieldGoalsAttempted",),
    "ft": ("freeThrowsMade-freeThrowsAttempted",), "oreb": ("offensiveRebounds",), "dreb": ("defensiveRebounds",),
    "reb": ("rebounds",), "ast": ("assists",), "stl": ("steals",), "blk": ("blocks",), "tov": ("turnovers",),
    "pts": ("points",),
}
TOTALS = ("pts", "reb", "ast", "stl", "blk", "tov")
RANGES = {"pts": 100, "reb": 40, "ast": 30, "stl": 15, "blk": 15, "tov": 15, "min": 70}


def has_player_stats(raw):
    """Both teams have a box-score section with at least one athlete who has numbers."""
    teams = raw.get("boxscore", {}).get("players", [])
    return len(teams) == 2 and all(any(a.get("stats") for s in t.get("statistics", []) for a in s.get("athletes", []))
                                   for t in teams)


def _row(stats, idx):
    """One box-score row in our names."""
    fgm, _ = made_attempted(stats[idx["fg"]])
    fg3m, _ = made_attempted(stats[idx["fg3"]])
    ftm, _ = made_attempted(stats[idx["ft"]])
    r = {k: num(stats[idx[k]]) for k in ("oreb", "dreb", "reb", "ast", "stl", "blk", "tov", "pts")}
    r.update(fgm=fgm, fg3m=fg3m, ftm=ftm, min=minutes(stats[idx["min"]]))
    return r


def parse_game(raw):
    """Stat lines for every athlete who played, plus the checks that the numbers add up.

    Returns {"game_id", "kickoff", "final", "teams", "lines": {athlete_id: line}, "problems": [...], "notes": [...]}.
    An athlete who didn't play has no line (he scores nothing; his holders are paid nothing)."""
    h = header(raw)
    lines, problems = {}, []
    players = raw.get("boxscore", {}).get("players", [])
    if len(players) != 2:
        problems.append(f"Box score has {len(players)} teams in it, not 2.")
    for tm in players:
        team = tm["team"]["abbreviation"]
        sections = [s for s in tm.get("statistics", []) if s.get("athletes")]
        if len(sections) != 1:
            problems.append(f"{team}: expected one player section in the box score, found {len(sections)}")
            continue
        sec = sections[0]
        idx = key_index(sec.get("keys", []), COLUMNS, team, "players", problems)
        if len(idx) != len(COLUMNS):
            continue
        rows = []
        for a in sec["athletes"]:
            stats = a.get("stats") or []
            if a.get("didNotPlay") or not stats:
                continue
            if len(stats) != len(sec["keys"]):
                problems.append(f"{team}: {a['athlete'].get('displayName')} has {len(stats)} numbers, "
                                f"expected {len(sec['keys'])}")
                continue
            r = _row(stats, idx)
            name = a["athlete"]["displayName"]
            if r["pts"] != 2 * r["fgm"] + r["fg3m"] + r["ftm"]:
                problems.append(f"{name}: {r['pts']} points doesn't match {r['fgm']} field goals, {r['fg3m']} threes "
                                f"and {r['ftm']} free throws")
            if r["reb"] != r["oreb"] + r["dreb"]:
                problems.append(f"{name}: {r['reb']} rebounds isn't {r['oreb']} offensive + {r['dreb']} defensive")
            for k, top in RANGES.items():
                if not 0 <= r[k] <= top:
                    problems.append(f"{name}: {k} = {r[k]} looks wrong")
            tens = sum(1 for k in ("pts", "reb", "ast", "stl", "blk") if r[k] >= 10)
            aid = str(a["athlete"]["id"])
            lines[aid] = {"athlete_id": aid, "name": name, "team": team, "min": round(r["min"], 2),
                          **{k: r[k] for k in ("pts", "reb", "ast", "stl", "blk", "tov", "fg3m")},
                          "dbl_dbl": int(tens >= 2), "tpl_dbl": int(tens >= 3)}
            rows.append(r)
        totals = sec.get("totals") or []
        if len(totals) == len(sec["keys"]):
            t = _row(totals, idx)
            for k in TOTALS + ("fgm", "fg3m", "ftm"):
                summed = sum(r[k] for r in rows)
                if summed != t[k]:
                    problems.append(f"{team} {k}: athletes add to {summed}, team total says {t[k]}")
        else:
            problems.append(f"{team}: no team totals row in the box score")
        pts = sum(r["pts"] for r in rows)
        if team in h["scores"] and pts != h["scores"][team]:
            problems.append(f"{team}: athletes scored {pts} points but the final score says {h['scores'][team]}")
    return {"game_id": h["game_id"], "kickoff": h["kickoff"], "final": h["final"], "teams": h["teams"],
            "lines": lines, "problems": problems, "notes": []}


FEED = DailyFeed("nba", "basketball/nba", SEASON, WEEK1, SCHEDULE_WEEKS, TEAMS, parse_game, has_player_stats)
WEEKS = FEED.weeks
week_schedule = FEED.week_schedule
parse_schedule = FEED.parse_schedule
game_summary = FEED.game_summary
fresh_game_summary = FEED.fresh_game_summary
week_of = FEED.week_of
