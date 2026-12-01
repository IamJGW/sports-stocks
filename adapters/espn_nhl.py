"""ESPN's public NHL feed: the only file that knows what an NHL box score looks like.

Stat line: {"athlete_id", "name", "team", "goalie", "toi", "goals", "assists", "shots", "ppg", "ppa", "wins",
"goals_against", "saves", "shutouts"} (the scoring keys are the economy's NHL Scoring weights).

Where each number comes from:
  - goals, assists, shots: the skaters' box-score rows; a goalie's goals and assists come from the scoring plays;
  - power-play goals and assists (ppg, ppa): the scoring plays marked power play (the box score has no such column);
  - goals against and saves: the goalies' rows;
  - wins: the winning team's goalie with the most ice time (the NHL credits the goalie in net for the winning goal;
    when a winning team used two goalies the parse adds a note so the hand check can look);
  - shutouts: a goalie who played his team's whole game alone and let in no goals (shoot-out tries don't count).
Shoot-out goals are not goals for scoring.

Checks before paying (any failure is a problem and nothing is paid that day):
  - each skater's goals and assists match the scoring plays he is named in;
  - each team's goals (plus one for a shoot-out win) match the final score;
  - each goalie's saves = shots against - goals against, allowing one more for each goal his team let in that ESPN
    records with no shot (play text with no shot type after "Goal (n)", e.g. EDM at VAN, 1 Oct 2026: an own goal credited to the last
    attacker isn't a shot on goal, so the goalie's 20 shots against, 8 goals against and 13 saves are all right);
    such a game leaves a note for the hand check;
  - every number is in a believable range.
Checked on 1 Dec 2026 against real box scores (tests/fixtures/real_nhl_*): the summary has no "scoringPlays" list, but
its "plays" carry scoringPlay, typed participants (scorer, assister) and a strength ("Even Strength", "Power Play",
"Empty Net", ...), so power-play points are read from ESPN itself; the plan's fallback isn't needed.
"""
import re
from datetime import date

from .espn_daily import DailyFeed, FeedError, header, key_index, minutes, num  # noqa: F401

SEASON = 2027
WEEK1 = date(2026, 9, 28)    # the Monday of opening week: ESPN's first regular-season night is Tue 29 Sep 2026 (checked 1 Dec)
SCHEDULE_WEEKS = 29          # through Sunday 18 April 2027, past the last regular-season day (10 Apr on ESPN's calendar)
TEAMS = ("ANA", "BOS", "BUF", "CAR", "CBJ", "CGY", "CHI", "COL", "DAL", "DET", "EDM", "FLA", "LA", "MIN", "MTL", "NJ",
         "NSH", "NYI", "NYR", "OTT", "PHI", "PIT", "SEA", "SJ", "STL", "TB", "TOR", "UTA", "VAN", "VGK", "WPG", "WSH")
STAT_KEYS = ("goals", "assists", "shots", "ppg", "ppa", "wins", "goals_against", "saves", "shutouts")

SKATER_COLUMNS = {"goals": ("goals",), "assists": ("assists",), "shots": ("shotsTotal", "shots"),
                  "toi": ("timeOnIce",)}
GOALIE_COLUMNS = {"goals_against": ("goalsAgainst",), "shots_against": ("shotsAgainst",), "saves": ("saves",),
                  "toi": ("timeOnIce",)}
RANGES = {"goals": 6, "assists": 7, "shots": 20, "goals_against": 12, "saves": 80}


def _sections(team_block):
    """(skater sections, goalie sections) of one team, told apart by name or by a saves column."""
    sk, gk = [], []
    for s in team_block.get("statistics", []):
        if not s.get("athletes"):
            continue
        is_goalie = (s.get("name") or "").lower() == "goalies" or "saves" in s.get("keys", [])
        (gk if is_goalie else sk).append(s)
    return sk, gk


def has_player_stats(raw):
    """Both teams have skater and goalie rows with numbers in them."""
    teams = raw.get("boxscore", {}).get("players", [])
    if len(teams) != 2:
        return False
    for t in teams:
        sk, gk = _sections(t)
        if not any(a.get("stats") for s in sk for a in s["athletes"]) or \
                not any(a.get("stats") for s in gk for a in s["athletes"]):
            return False
    return True


def _is_shootout(play):
    period = play.get("period", {})
    return bool(play.get("shootoutPlay")) or "shoot" in str(period.get("type", "")).lower() or \
        num(period.get("number", 0)) >= 5


def _is_power_play(play):
    s = play.get("strength") or {}
    text = " ".join(str(x) for x in (s.get("text"), s.get("abbreviation"), s.get("type"))).lower()
    return "power play" in text or text.split()[:1] in (["ppg"], ["pp"])


def scoring_plays(raw, team_ids):
    """Non-shoot-out goals as (team, scorer id, [assist ids], power play?), or None when the feed has no scoring
    plays at all. team_ids maps ESPN team ids to abbreviations, for plays that name the team only by id."""
    plays = raw.get("scoringPlays")
    if plays is None:
        plays = [p for p in raw.get("plays", []) if p.get("scoringPlay")] if "plays" in raw else None
    if plays is None:
        return None
    out = []
    for p in plays:
        if _is_shootout(p):
            continue
        t = p.get("team", {})
        team = t.get("abbreviation") or team_ids.get(str(t.get("id")))
        people = p.get("participants") or []
        if any(x.get("type") for x in people):   # typed: scorer / assister (the goalie scored on is left out)
            scorer = [x for x in people if str(x.get("type")).lower() in ("scorer", "goal", "goalscorer")][:1]
            helpers = [x for x in people if str(x.get("type")).lower() in ("assister", "assist")]
        else:                                    # untyped: scorer first, then the assists
            scorer, helpers = people[:1], people[1:]
        out.append((team, str(scorer[0]["athlete"]["id"]) if scorer else None,
                    [str(x["athlete"]["id"]) for x in helpers], _is_power_play(p)))
    return out


_SHOT_GOAL = re.compile(r"Goal \(\d+\)\s+[A-Za-z]")   # "Goal (9) Wrist Shot": a goal from a shot


def _goals_without_a_shot(raw, team_ids):
    """Goals ESPN records with no shot, by the team that let them in: the play text names no shot type after "Goal (n)"
    ("Jack Roslovic Goal (5), assists: none") or has no "Goal (n)" at all (", assists: none"). A play with no text at
    all is not one: only ESPN's own wording marks it."""
    plays = raw.get("scoringPlays")
    if plays is None:
        plays = [p for p in raw.get("plays", []) if p.get("scoringPlay")]
    out = {}
    for p in plays:
        if _is_shootout(p) or not p.get("text") or _SHOT_GOAL.search(p["text"]):
            continue
        t = p.get("team", {})
        scored = t.get("abbreviation") or team_ids.get(str(t.get("id")))
        for other in team_ids.values():
            if other != scored:
                out[other] = out.get(other, 0) + 1
    return out


def parse_game(raw):
    """Stat lines for every skater and goalie who played, plus the checks that the numbers add up.

    Returns {"game_id", "kickoff", "final", "teams", "lines": {athlete_id: line}, "problems": [...], "notes": [...]}."""
    h = header(raw)
    shootout = "SO" in h["detail"].upper().replace("/", " ").split()
    lines, problems, notes = {}, [], []
    teams = raw.get("boxscore", {}).get("players", [])
    if len(teams) != 2:
        problems.append(f"Box score has {len(teams)} teams in it, not 2.")
    team_ids = {str(t["team"].get("id")): t["team"]["abbreviation"] for t in teams}
    goalies = {}   # team -> [(athlete id, toi)]
    goals_by_team = {}
    no_shot = _goals_without_a_shot(raw, team_ids)   # team that let them in -> count

    def new_line(aid, name, team, goalie, toi):
        lines[aid] = {"athlete_id": aid, "name": name, "team": team, "goalie": goalie, "toi": round(toi, 2),
                      **{k: 0 for k in STAT_KEYS}}
        return lines[aid]

    for tm in teams:
        team = tm["team"]["abbreviation"]
        sk, gk = _sections(tm)
        if not sk or not gk:
            problems.append(f"{team}: the box score is missing its skaters or its goalies")
        goals_by_team[team] = 0
        for s in sk:
            idx = key_index(s.get("keys", []), SKATER_COLUMNS, team, s.get("name", "skaters"), problems)
            if len(idx) != len(SKATER_COLUMNS):
                continue
            for a in s["athletes"]:
                stats = a.get("stats") or []
                if a.get("didNotPlay") or not stats:
                    continue
                toi = minutes(stats[idx["toi"]])
                if toi <= 0:
                    continue
                ln = new_line(str(a["athlete"]["id"]), a["athlete"]["displayName"], team, False, toi)
                for k in ("goals", "assists", "shots"):
                    ln[k] = num(stats[idx[k]])
                goals_by_team[team] += ln["goals"]
        for s in gk:
            idx = key_index(s.get("keys", []), GOALIE_COLUMNS, team, s.get("name", "goalies"), problems)
            if len(idx) != len(GOALIE_COLUMNS):
                continue
            for a in s["athletes"]:
                stats = a.get("stats") or []
                if a.get("didNotPlay") or not stats:
                    continue
                toi = minutes(stats[idx["toi"]])
                if toi <= 0:
                    continue
                ln = new_line(str(a["athlete"]["id"]), a["athlete"]["displayName"], team, True, toi)
                ln["goals_against"], ln["saves"] = num(stats[idx["goals_against"]]), num(stats[idx["saves"]])
                sa = num(stats[idx["shots_against"]])
                extra = ln["saves"] - (sa - ln["goals_against"])
                if not 0 <= extra <= no_shot.get(team, 0):
                    problems.append(f"{ln['name']}: {ln['saves']} saves isn't {sa} shots against - "
                                    f"{ln['goals_against']} goals against")
                elif extra:
                    notes.append(f"{ln['name']}: {ln['saves']} saves from {sa} shots against and "
                                 f"{ln['goals_against']} goals against; {extra} of the goals had no shot (ESPN)")
                goalies.setdefault(team, []).append((ln["athlete_id"], toi))

    # Goals, assists and power-play points from the scoring plays, checked against the skaters' rows.
    plays = scoring_plays(raw, team_ids)
    if plays is None:
        problems.append("No scoring plays in the box score, so power-play points can't be read.")
    else:
        named = {}
        for team, scorer, helpers, pp in plays:
            if team not in goals_by_team:
                problems.append(f"A scoring play is for {team}, which isn't in this game.")
                continue
            for aid, kind in [(scorer, "goals")] + [(x, "assists") for x in helpers]:
                if aid is None or aid not in lines:
                    problems.append(f"{team}: a scoring play names athlete {aid}, who has no row in the box score")
                    continue
                named.setdefault(aid, {"goals": 0, "assists": 0})[kind] += 1
                if pp:
                    lines[aid]["ppg" if kind == "goals" else "ppa"] += 1
        for aid, ln in lines.items():
            got = named.get(aid, {"goals": 0, "assists": 0})
            if ln["goalie"]:   # a goalie's goal or assist is only in the scoring plays
                ln["goals"], ln["assists"] = got["goals"], got["assists"]
                if ln["team"] in goals_by_team:
                    goals_by_team[ln["team"]] += ln["goals"]
            elif (ln["goals"], ln["assists"]) != (got["goals"], got["assists"]):
                problems.append(f"{ln['name']}: box score says {ln['goals']} goals and {ln['assists']} assists, the "
                                f"scoring plays say {got['goals']} and {got['assists']}")
        for team in goals_by_team:
            n = sum(1 for p in plays if p[0] == team)
            if n != goals_by_team[team]:
                problems.append(f"{team}: players scored {goals_by_team[team]} goals but there are {n} scoring plays")

    # The final score, the win and the shut-out.
    final = dict(h["scores"])
    if len(final) == 2 and len(goals_by_team) == 2:
        (a, ga), (b, gb) = goals_by_team.items()
        winner = None
        if final.get(a, -1) != final.get(b, -1):
            winner = a if final[a] > final[b] else b
        for team, g in goals_by_team.items():
            want = g + (1 if shootout and team == winner else 0)
            if final.get(team) != want:
                problems.append(f"{team}: {g} goals{' and a shoot-out win' if want != g else ''} but the final "
                                f"score says {final.get(team)}")
        if winner is None:
            problems.append("The final score is a tie.")
        elif goalies.get(winner):
            used = sorted(goalies[winner], key=lambda x: -x[1])
            lines[used[0][0]]["wins"] = 1
            if len(used) > 1:
                notes.append(f"{winner} used {len(used)} goalies; the win went to {lines[used[0][0]]['name']} "
                             "(most ice time). Check who was in net for the winning goal.")
        for team, other in ((a, b), (b, a)):
            if len(goalies.get(team, [])) == 1 and goals_by_team[other] == 0:
                aid = goalies[team][0][0]
                if lines[aid]["goals_against"] == 0:
                    lines[aid]["shutouts"] = 1
            ga_sum = sum(lines[g]["goals_against"] for g, _ in goalies.get(team, []))
            if ga_sum > goals_by_team[other]:
                problems.append(f"{team}'s goalies let in {ga_sum} but {other} scored {goals_by_team[other]}")

    for ln in lines.values():
        for k, top in RANGES.items():
            if not 0 <= ln[k] <= top:
                problems.append(f"{ln['name']}: {k} = {ln[k]} looks wrong")
    return {"game_id": h["game_id"], "kickoff": h["kickoff"], "final": h["final"], "teams": h["teams"],
            "lines": lines, "problems": problems, "notes": notes}


FEED = DailyFeed("nhl", "hockey/nhl", SEASON, WEEK1, SCHEDULE_WEEKS, TEAMS, parse_game, has_player_stats)
WEEKS = FEED.weeks
week_schedule = FEED.week_schedule
parse_schedule = FEED.parse_schedule
game_summary = FEED.game_summary
fresh_game_summary = FEED.fresh_game_summary
week_of = FEED.week_of
