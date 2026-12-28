"""The overnight update against the online database: python3 tools/nightly.py --online.

The Milestone 1 code (engine/nightly.py, pricing.py) still does the scoring, payouts, fair values and re-checks: the
robot copies the season's shared rows into an in-memory save, runs that code on it a day at a time, and sends each
day's new rows to the database in one call (robot_day in db/migrations/005_robot.sql), which puts the whole day in
or none of it. Dividends are worked out here too (nightly.dividend_cents) from each league's holdings at record
time; the database recounts the shares before inserting them, and the robot reads them back and checks them again.

Every run, in order: bring the schedule up to date; each day not yet processed (a day that can't be paid stops the
run and holds back the days after it); move traded athletes to their new team (when rosters is on); close leagues
past their end date; award achievements (a failure is only logged); the daily self-check in every league;
the status row the banner reads. Returns 0 when all is well, 1 when it stopped (the status row and output say why).
"""
import json
import os
import re
from datetime import date, timedelta

from . import indexes as I
from . import ledger as L
from . import nightly as N
from .online import OnlineError


# A game ESPN is still playing (not one that hasn't started, or was called off).
PLAYING = re.compile(r"isn't final yet \(STATUS_\w*(IN_PROGRESS|HALFTIME|END_PERIOD|OVERTIME|END_OF)\w*\)\.$")
WAIT_UNTIL_HOUR = 9   # Eastern: before this, yesterday's late games still playing is a wait, not a failure


def still_playing(day, problems, now):
    """True when a stop is only yesterday's games still being played and it's before WAIT_UNTIL_HOUR Eastern (Justin,
    10 Dec: GitHub starts scheduled runs hours late, so one can land at midnight during a West Coast game). The run
    then exits cleanly: nothing is paid for the day, the status row still says why, and the next run pays it. Any
    other stop (a box score that doesn't add up, a game not final later in the morning) still fails."""
    east = now.astimezone(L.EASTERN)
    lines = [x for x in str(problems).splitlines() if x.strip()]
    return (east.hour < WAIT_UNTIL_HOUR and day == (east.date() - timedelta(days=1)).isoformat() and bool(lines)
            and all(PLAYING.search(x) for x in lines))


MAX_HELD = 3        # games waiting at once in one sport; more than this looks like ESPN changed something, not a slip
HELD_TOO_LONG = 5   # days after which every run fails until the game is settled (a week later its weekly re-check is late)


def to_hold(e, set_aside):
    """The games to hold on their own when a day can't be paid (e: the NotReady), or [] to stop the whole day as before.
    Only a finished game whose box score was read but doesn't add up is held. Any other trouble that day (a game not
    final, a download that failed, no player stats yet), or more than MAX_HELD games waiting in the sport, stops it."""
    if not e.bad or any(p is None or not p["final"] for _, _, p in e.bad):
        return []
    return [(g, found) for g, found, _ in e.bad] if len(e.bad) + len(set_aside) <= MAX_HELD else []


def held_lines(conn, still_bad, new, today):
    """(lines about every game still held, True if a person should be told: one is newly held or has waited too long)."""
    out, tell = [], False
    for gid, found in still_bad.items():
        g = conn.execute("SELECT * FROM games WHERE id = ?", (gid,)).fetchone()
        days = (date.fromisoformat(today) - date.fromisoformat(g["day"])).days
        late = days >= HELD_TOO_LONG
        tell = tell or late or gid in new
        text = (f"{'NEWLY HELD' if gid in new else 'STILL HELD'}: {g['away']} at {g['home']} ({g['day']}, game {gid}). "
                + "; ".join(found) + ". Only this game waits; it is paid by itself once ESPN's numbers add up."
                + (f" It has waited {days} days: ask Justin whether to pay it as it stands (tools/nightly.py --pay-as-is)."
                   if late else ""))
        mark = "::error::" if late or gid in new else "::warning::"
        out.append((mark if os.environ.get("GITHUB_ACTIONS") else "") + text)
    return out, tell


class Stopped(Exception):
    """The run can't go on. The message is what the status row and the failure email say."""


def _utc(text):
    """A time read from the database ('2026-10-25T17:00:00+00:00', maybe with a fraction) as the save's UTC text."""
    return None if text is None else L.utc_text(L.parse_utc(text[:19]))


def _num(text):
    return None if text is None else float(text)


def mirror(project, season):
    """The season's shared rows in an in-memory save (Milestone 1 tables, ESPN ids), and the games set aside.
    Read through robot_season, which sends every number exactly."""
    conn, set_aside, _ = mirror_with_indexes(project, season)
    return conn, set_aside


def mirror_with_indexes(project, season):
    """mirror(), plus the season's index units (engine/indexes.from_season; None before migration 012). Indexes not
    yet listed are listed first (robot_list_indexes), so a new season or a team that reached 4 athletes gets one."""
    d = project.rpc("robot_season", p_season=season)
    if "indexes" in d and d["season"] and project.rpc("robot_list_indexes", p_season=season):
        d = project.rpc("robot_season", p_season=season)
    s = d["season"]
    if not s:
        raise Stopped(f"No season {season} in the database.")
    conn = L.connect(":memory:")
    conn.execute("BEGIN")
    for key in ("season", "sport", "economy", "created_at"):
        L.set_meta(conn, key, s[key])
    L.set_meta(conn, "rate", float(s["rate"]))
    for a in d["athletes"]:
        conn.execute("INSERT INTO athletes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (a["espn_id"], a["ticker"], a["name"], a["team"], a["pos"], a["grp"], float(a["prior_ppg"]),
                      float(a["prior_ptg"]), float(a["start_price"]), float(a["step_shares"]), float(a["fair_value"])))
    for g in d["groups"]:
        conn.execute("INSERT INTO groups VALUES (?,?)", (g["name"], float(g["multiplier"])))
    for c in d["group_checks"]:
        conn.execute("INSERT INTO group_checks VALUES (?,?,?,?,?,?)", (c["week"], c["grp"], _num(c["actual"]),
                     _num(c["promised"]), _num(c["ratio"]), float(c["multiplier"])))
    set_aside = set()
    for g in d["games"]:
        conn.execute("INSERT INTO games VALUES (?,?,?,?,?,?,?,?,?)",
                     (g["espn_id"], g["week"], _utc(g["kickoff"]), g["day"], g["home"], g["away"], int(g["playoff"]),
                      g["status"], _utc(g["processed_at"])))
        if g["set_aside_at"] and not g["processed_at"]:
            set_aside.add(g["espn_id"])
    for r in d["stat_lines"]:
        conn.execute("INSERT INTO stat_lines VALUES (?,?,?,?,?)",
                     (r["game_id"], r["athlete_id"], r["team"], json.dumps(r["stats"]), float(r["points"])))
    conn.execute("COMMIT")
    return conn, set_aside, I.from_season(d)


def push_schedule(project, season, conn):
    """Send every unprocessed game's kickoff, teams and status (the database changes only what differs)."""
    games = [{"espn_id": g["id"], "week": g["week"], "kickoff": g["kickoff"], "day": g["day"], "home": g["home"],
              "away": g["away"], "status": g["status"]}
             for g in conn.execute("SELECT * FROM games WHERE processed_at IS NULL")]
    return project.rpc("robot_sync_games", p_season=season, p_games=games)


def day_rows(project, season, conn, day, parsed, report, indexes=None):
    """What robot_day needs for a day the in-memory save has just processed. With indexes (the season's index units,
    as mirror_with_indexes reads them), also each index's update (engine/indexes.day_rows): its NAV, unit
    dividends and new weights, for robot_index_day; the indexes' new state is under the key '_indexes', which the
    caller takes out before sending."""
    pre = season + ":"
    ids = [g["id"] for g, _ in parsed]
    marks = ",".join("?" * len(ids))
    q = lambda sql, *a: [dict(r) for r in conn.execute(sql, a)]  # noqa: E731
    rate = L.meta(conn, "rate")
    payouts = q(f"SELECT * FROM payouts WHERE game_id IN ({marks})", *ids)
    # Record time is each game's kickoff: the database lists the day's games with their kickoffs, and the holdings at
    # every kickoff that day. A game's payouts go to the holders at its own kickoff.
    got = project.rpc("robot_game_holders", p_season=season, p_day=day)
    kick = {g: L.kickoff_record_time(k) for g, k in got["games"].items()}
    holders = {}
    for h in got["holders"]:
        holders.setdefault((L.kickoff_record_time(h["kickoff"]), h["athlete_id"]), []).append(h)
    dividends = []
    for p in payouts:
        if pre + p["game_id"] not in kick:
            raise OnlineError(f"Game {pre + p['game_id']} isn't one of the database's games on {day}.")
        for h in holders.get((kick[pre + p["game_id"]], pre + p["athlete_id"]), []):
            dividends.append({"market_id": h["market_id"], "game_id": pre + p["game_id"], "athlete_id": h["athlete_id"],
                              "member_id": h["member_id"], "shares": h["shares"],
                              "cents": N.dividend_cents(h["shares"], p["points"], rate, p["boost"])})
    weeks = sorted({c["week"] for c in report["group_checks"]})
    shared = {k: v for k, v in report.items() if k not in ("players", "busiest")}
    rows = {
        "games": [pre + i for i in ids],
        "stat_lines": [{**s, "game_id": pre + s["game_id"], "athlete_id": pre + s["athlete_id"],
                        "stats": json.loads(s["stats"])}
                       for s in q(f"SELECT * FROM stat_lines WHERE game_id IN ({marks})", *ids)],
        "payouts": [{"game_id": pre + p["game_id"], "athlete_id": pre + p["athlete_id"], "points": p["points"],
                     "boost": p["boost"], "per_share": p["per_share"]} for p in payouts],
        "dividends": dividends,
        "athletes": [{"id": pre + a["id"], "team": a["team"], "fair_value": a["fair_value"]}
                     for a in q("SELECT id, team, fair_value FROM athletes")],
        "groups": q("SELECT name, multiplier FROM groups"),
        "group_checks": [c for w in weeks for c in q("SELECT * FROM group_checks WHERE week = ?", w)],
        "fair_values": [{"athlete_id": pre + f["athlete_id"], "fair_value": f["fair_value"]}
                        for f in q("SELECT athlete_id, fair_value FROM fair_values WHERE day = ?", day)],
        "report": shared,
    }
    if indexes is not None:
        extra, state, lines = I.day_rows(indexes, conn, season, ids, holders, kick)
        for k in ("payouts", "dividends", "athletes", "fair_values"):
            rows[k] += extra[k]
        rows["index_weights"] = extra["index_weights"]
        rows["report"] = {**shared, "indexes": lines}
        rows["_indexes"] = state
    return rows


def index_watch(rows):
    """Lines flagging any index whose unit value (NAV) left the usual range at this update (config/divisions.json
    watch_nav). Only a flag: nothing changes and the run goes on. On GitHub each is also a warning on the run's page;
    the daily games cycle reads the same thing with tools/index_check.py --watch."""
    out = []
    for x in (rows.get("report") or {}).get("indexes") or []:
        if x.get("outside_usual_range"):
            text = (f"Index watch: {x['ticker']} ({x['name']}) is ${x['nav']:,.2f} a unit, outside the usual "
                    f"${I.WATCH[0]:,}-${I.WATCH[1]:,}.")
            out.append(("::warning::" if os.environ.get("GITHUB_ACTIONS") else "") + text)
    return out


def read_back(project, rows):
    """After a day is in: the dividends and payouts stored are exactly the ones sent."""
    games = "in.(" + ",".join(f'"{g}"' for g in rows["games"]) + ")"
    key = lambda d: (d["market_id"], d["game_id"], d["athlete_id"], d["member_id"])  # noqa: E731
    sent = {key(d): (d["shares"], d["cents"]) for d in rows["dividends"]}
    got = {key(d): (d["shares"], d["cents"]) for d in project.select("dividends", game_id=games)}
    problems = []
    if sent != got:
        problems.append(f"dividends: sent {len(sent)}, stored {len(got)}, "
                        f"{len(set(sent.items()) ^ set(got.items()))} differ")
    sent = {(p["game_id"], p["athlete_id"]): p["per_share"] for p in rows["payouts"]}
    got = {(p["game_id"], p["athlete_id"]): p["per_share"] for p in project.select("payouts", game_id=games)}
    if sent.keys() != got.keys() or any(abs(sent[k] - got[k]) > 1e-12 * max(1.0, abs(sent[k])) for k in sent):
        problems.append("payouts don't match what was sent")
    return problems


def push_teams(project, season, conn, rosters, now, log=print):
    """Move athletes to the team ESPN's rosters list them on today (nightly.sync_teams decides, on the in-memory
    save), then the same moves in the database. Each move only changes a row still on the old team. Returns the
    sync_teams result."""
    result = N.sync_teams(conn, rosters, now)
    for aid, old, new in result["moved"]:
        project.update("athletes", {"team": new}, id=f"eq.{season}:{aid}", team=f"eq.{old}")
    text = N.teams_text(conn, result)
    if text:
        log(text)
    return result


def leagues_to_check(project, season, now):
    """Every league trading this season that is open or closed in the last week."""
    since = (now - timedelta(days=7)).isoformat()
    return [m["id"] for m in project.select("markets", seasons=f"cs.{{{season}}}",
                                            **{"or": f"(closed_at.is.null,closed_at.gt.{since})"}, order="id")]


def weeks_to_read(conn, feed, weeks, today):
    """The schedule weeks worth asking ESPN about. A daily sport (NBA, NHL: feed.week_of) skips past weeks whose games
    are all paid: the online robot keeps no saved copies, so without this every run would read every past day again
    (one request a day: about 350 a sport by spring). Kept: weeks with an unpaid game, weeks with no games yet, and
    every week from this one on (weeks still to come cost no request until their days arrive). The NFL reads all its 18 weeks, as before."""
    if not hasattr(feed, "week_of"):
        return weeks
    upto = feed.week_of(today) + 1
    seen, unpaid = set(), set()
    for r in conn.execute("SELECT week, processed_at FROM games"):
        seen.add(r[0])
        if r[1] is None:
            unpaid.add(r[0])
    return [w for w in weeks if w in unpaid or w >= upto - 1 or w not in seen]


def run(project, season, feed, now, offline=False, quiet=False, log=print, weeks=range(1, 19),
        rosters=False, hold_bad=False, accept=None, off_by_one=()):
    """One run of the online robot. now: the moment it runs as (Eastern 'today' comes from it). rosters: also read
    ESPN's rosters and move traded athletes (only for a run at the real time: rosters are today's, not now's).
    hold_bad (config/online.json "hold_bad_games"): a box score that doesn't add up holds only its own game (to_hold);
    without it, it stops the day and every later day. accept: see nightly.fetch_day.
    off_by_one (config "pay_off_by_one"): the sports where a game whose only problem is one team total off by exactly 1 is
    paid in this run on the athletes' lines (nightly.off_by_one), up to MAX_HELD such games a day.
    A run that newly holds a game, or finds one held too long, pays the rest and still returns 1, so GitHub emails."""
    today = L.eastern_day(now)
    stopped_on = reason = waiting = None
    still_bad, new = {}, set()
    tell = False
    try:
        conn, set_aside, indexes = mirror_with_indexes(project, season)
        N.sync_schedule(conn, feed, weeks=weeks_to_read(conn, feed, weeks, today), offline=offline)
        changed = push_schedule(project, season, conn)
        if changed:
            log(f"Schedule: {changed} game(s) added or changed.")
        days = N.days_to_process(conn, today)
        small = MAX_HELD if L.meta(conn, "sport") in off_by_one else 0
        if not days:
            log("Nothing new to process: every finished game is already paid.")
        for day in days:
            as_is = {}
            try:
                parsed = N.fetch_day(conn, day, feed, offline=offline, set_aside=set_aside, accept=accept,
                                     still_bad=still_bad, small=small, as_is=as_is)
            except N.NotReady as stop_:
                e = stop_
                hold = to_hold(e, set_aside) if hold_bad else []
                for g, found in hold:   # marked in the database first, so the market maker and the banner know
                    project.rpc("robot_set_aside", p_game=f"{season}:{g['id']}", p_reason="Robot: " + "; ".join(found))
                    set_aside.add(g["id"])
                    new.add(g["id"])
                    still_bad[g["id"]] = found
                parsed = e.good if hold else None
            if parsed is None:
                stopped_on, reason = day, str(e)
                if still_playing(day, e, now):
                    waiting = reason
                    log(f"Waiting on {day}: games still being played; nothing paid for it yet, the next run will:\n{e}")
                else:
                    log(f"Stopped at {day}; nothing paid for it:\n{e}")
                break
            if not parsed:
                log(f"{day}: only set-aside games left, still waiting on a good box score.")
                continue
            report = N.process_day(conn, day, parsed, now)
            rows = day_rows(project, season, conn, day, parsed, report, indexes)
            state = rows.pop("_indexes", None)
            set_aside -= {g["id"] for g, _ in parsed}   # a held game that is being paid is no longer waiting
            try:
                got = project.rpc("robot_day" if indexes is None else "robot_index_day", p_season=season, p_day=day,
                                  p=rows)
            except OnlineError as e:
                stopped_on, reason = day, f"The database refused {day}'s update: {e}"
                log(f"Stopped at {day}; nothing paid for it:\n{reason}")
                break
            if got.get("skipped"):
                # Another run did this day, so the indexes moved on there too: read them again.
                log(f"{day}: already in (another run did it).")
                if indexes is not None:
                    indexes = mirror_with_indexes(project, season)[2]
                continue
            if indexes is not None:
                indexes = state
            problems = read_back(project, rows)
            if problems:
                raise Stopped(f"{day} is in, but reading it back found: " + "; ".join(problems))
            for found in as_is.values():
                log(("::warning::" if os.environ.get("GITHUB_ACTIONS") else "") + f"PAID AS IT STANDS ({day}): "
                    + "; ".join(found) + ". Off by one, so it was paid on the athletes' numbers; that is final.")
            for text in index_watch(rows):
                log(text)
            if quiet:
                log(f"{day}: {got['games']} games, dividends ${got['dividend_cents'] / 100:,.2f} in "
                    f"{got['reports']} league(s), {got['fills']} overnight fill(s)"
                    + (f", group re-check after week {report['group_checks'][0]['week']}"
                       if report["group_checks"] else ""))
            else:
                log(N.report_text(report) + f"\n\nDividends ${got['dividend_cents'] / 100:,.2f} in {got['reports']} "
                    f"league(s); {got['fills']} order(s) filled overnight.\n")
        lines, tell = held_lines(conn, still_bad, new, today)
        tell = tell and hold_bad   # switched off, a game set aside by hand never fails a run, as before
        for text in lines:
            log(text)
        if rosters and hasattr(feed, "team_rosters"):
            try:
                where = feed.team_rosters(offline=offline)
            except feed.FeedError as e:
                where = None
                log(f"Teams not checked this run: {e}")
            push_teams(project, season, conn, where, now, log)
        ended = project.rpc("end_leagues", p_today=today)
        if ended:
            log(f"Leagues ended: {len(ended)}.")
        award_achievements(project, log)
        bad = []
        for m in leagues_to_check(project, season, now):
            bad += [f"league {m}: {p['problem']} ({p['detail']})" for p in project.rpc("check_league", p_market=m)]
        if bad:
            raise Stopped("The daily self-check failed: " + "; ".join(bad[:10])
                          + (f" (and {len(bad) - 10} more)" if len(bad) > 10 else ""))
    except (Stopped, OnlineError) as e:
        reason = str(e)
        log(f"Stopped: {reason}")
    except Exception as e:  # anything unexpected still reaches the status row before the run fails
        reason = f"The robot crashed: {type(e).__name__}: {e}"
        log(reason)
        _finish(project, season, stopped_on, reason, log)
        raise
    _finish(project, season, stopped_on, reason, log)
    return 1 if tell or (reason and reason != waiting) else 0


def run_all(project, seasons, now, offline=False, quiet=False, log=print, feed_for=None, rosters=False,
            hold_bad=False, accept=None, off_by_one=()):
    """One run for every sport: each season in turn, each on its own, so a sport that stops (a box score that doesn't
    add up) doesn't hold back the others. feed_for(season) -> (adapter, weeks); default adapters.feeds.for_season.
    Returns 0 when every season ran clean, 1 when any stopped or crashed (its status row says why)."""
    if feed_for is None:
        from adapters.feeds import for_season as feed_for
    worst = 0
    for season in seasons:
        if len(seasons) > 1:
            log(f"--- {season}")
        try:
            feed, weeks = feed_for(season)
            worst = max(worst, run(project, season, feed, now, offline=offline, quiet=quiet, log=log, weeks=weeks,
                                   rosters=rosters, hold_bad=hold_bad, accept=accept,
                                   off_by_one=off_by_one))
        except Exception as e:  # run() has already written the status row; the next sport still gets its turn
            log(f"{season} crashed: {type(e).__name__}: {e}")
            worst = 1
    return worst


def award_achievements(project, log=print):
    """Badges for everyone (award_all_achievements in db/migrations/011_achievements.sql), after the day's payouts and
    after leagues close. Its own calls, not part of robot_day: each does a few seconds' worth of players and says where
    it stopped. If one fails, the run says so and carries on. Returns {players, new}, or None after a failure."""
    done, after = {"players": 0, "new": 0}, None
    try:
        for _ in range(500):
            got = project.rpc("award_all_achievements", p_after=after)
            done["players"] += got["players"]
            done["new"] += got["new"]
            after = got.get("next")
            if not after:
                break
        else:
            raise Stopped("still going after 500 calls")
    except Exception as e:  # noqa: BLE001 - badges never stop a run
        log(f"Achievements not awarded this run: {type(e).__name__}: {e}")
        return None
    if done["new"]:
        log(f"Achievements: {done['new']} new across {done['players']} player(s).")
    return done


def _finish(project, season, stopped_on, reason, log):
    try:
        project.rpc("robot_finish", p_season=season, p_stopped_on=stopped_on, p_reason=reason)
    except OnlineError as e:
        log(f"Couldn't write the status row either: {e}")

