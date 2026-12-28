"""The nightly job, run by hand: python3 tools/nightly.py

Fetches every finished game since the last run, checks the box scores, pays dividends, updates fair values, runs
the weekly group re-check after each NFL week, and writes the market report (also saved in save/reports/). Then it
moves traded athletes to the team ESPN's rosters list them on (not with --as-of or --offline; see TEAM_MOVES.md).

Options:
  --as-of 2026-10-12   run as if it were 4 a.m. Eastern that morning (for catching up or replaying)
  --offline            use only saved box scores, download nothing
  --save PATH          a different save file (default save/game.sqlite)
If a game isn't final or its box score doesn't add up, the job stops, pays nothing for that day, and says why.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from adapters import espn_nfl as feed  # noqa: E402
from engine import ledger as L, nightly as N, pricing  # noqa: E402
from engine import robot  # noqa: E402
from engine.online import OnlineError, Project  # noqa: E402

DEFAULT_SAVE = os.path.join(ROOT, "save", "game.sqlite")


def as_of(text):
    y, m, d = map(int, text.split("-"))
    return datetime(y, m, d, 4, 0, tzinfo=L.EASTERN).astimezone(timezone.utc)


def sync_rosters(conn, now, args):
    """Move traded athletes to the team ESPN's rosters list them on today. Only at the real time and online: rosters
    are today's, so a replay (--as-of) or an offline run leaves teams to the stat lines."""
    if args.offline or args.as_of:
        return
    try:
        rosters = feed.team_rosters()
    except feed.FeedError as e:
        print(f"Teams not checked this run: {e}")
        return
    text = N.teams_text(conn, N.sync_teams(conn, rosters, now))
    if text:
        print(text)


def check_corrections(conn, week):
    """Download a finished week's box scores again and list any athlete whose points have changed since we paid."""
    notes = []
    weights = L.economy(conn)["sports"]["NFL"]["scoring"]
    for g in conn.execute("SELECT id, home, away FROM games WHERE week = ? AND processed_at IS NOT NULL", (week,)):
        p = feed.parse_game(feed.fresh_game_summary(g["id"]))
        for r in conn.execute("SELECT s.athlete_id, s.points, a.ticker FROM stat_lines s JOIN athletes a "
                              "ON a.id = s.athlete_id WHERE s.game_id = ?", (g["id"],)):
            line = p["lines"].get(r["athlete_id"])
            now_pts = round(pricing.score({k: line[k] for k in weights}, weights), 2) if line else 0.0
            if abs(now_pts - r["points"]) > 0.005:
                notes.append(f"{r['ticker']} ({g['away']} at {g['home']}): paid on {r['points']:.2f} pts, "
                             f"ESPN now says {now_pts:.2f}. Not changed (Milestone 1 pays once).")
    return notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--save", default=DEFAULT_SAVE)
    ap.add_argument("--quiet", action="store_true", help="print only a one-line summary per day")
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--target", choices=["live", "test"],
                    help="with --online, required: live is the friends' game (the GitHub robot says --target live)")
    ap.add_argument("--season", help="online season id, or several joined by commas (default: config/online.json)")
    ap.add_argument("--set-aside", metavar="GAME_ID")
    ap.add_argument("--reason")
    ap.add_argument("--pay-as-is", metavar="SEASON:GAME_ID", help="online: pay a game already set aside on the athletes' "
                    "lines as ESPN has them now. Can't be undone: needs Justin's yes. Also give --problem and --reason")
    ap.add_argument("--problem", help="with --pay-as-is: the held game's one problem, word for word from the robot's log")
    args = ap.parse_args()
    if args.online:
        if not args.target:
            sys.exit("Refused: say which project with --target test or --target live. Live is where friends play; "
                     "the nightly robot on GitHub already says --target live.")
        sys.exit(main_online(args))
    if not os.path.exists(args.save):
        sys.exit("No game yet. Start one with: python3 tools/new_game.py")
    now = as_of(args.as_of) if args.as_of else datetime.now(timezone.utc)
    conn = L.connect(args.save)
    N.sync_schedule(conn, feed, offline=args.offline)
    days = N.days_to_process(conn, L.eastern_day(now))
    if not days:
        print("Nothing new to process: every finished game is already paid.")
    reports = os.path.join(os.path.dirname(os.path.abspath(args.save)), "reports")
    os.makedirs(reports, exist_ok=True)
    weeks = []
    for day in days:
        try:
            parsed = N.fetch_day(conn, day, feed, offline=args.offline)
        except N.NotReady as e:
            print(f"Stopped at {day}; nothing paid for it:\n{e}")
            sync_rosters(conn, now, args)
            sys.exit(1)
        report = N.process_day(conn, day, parsed, now)
        text = N.report_text(report)
        # Stat corrections usually land within a few days, so when a week finishes, look at the week before it.
        recent = (now - L.parse_utc(L.record_time(day))).days <= 3  # not while catching up on old weeks
        if report["group_checks"] and recent and not args.offline and not args.as_of:
            week = report["group_checks"][0]["week"] - 1
            if week >= 1:
                notes = check_corrections(conn, week)
                text += "\n\nStat corrections for week %d: %s" % (week, "\n  " + "\n  ".join(notes) if notes else "none")
        week = conn.execute("SELECT MAX(week) FROM games WHERE day = ?", (day,)).fetchone()[0]
        if week not in weeks:
            weeks.append(week)
        with open(os.path.join(reports, f"{day}.txt"), "w") as f:
            f.write(text + "\n")
        if args.quiet:
            paid = sum(p["dividend_cents"] for p in report["players"])
            print(f"{day}: {len(report['games'])} games, dividends ${paid / 100:,.2f}"
                  + (f", group re-check after week {report['group_checks'][0]['week']}" if report["group_checks"] else ""))
        else:
            print(text + "\n")
    sync_rosters(conn, now, args)
    write_hand_checks(conn, weeks, args.save)


def online_seasons(arg, cfg):
    """The seasons the robot runs: --season (one id, or several joined by commas), else config/online.json's
    "seasons" list, else its single "season"."""
    if arg:
        return [s.strip() for s in arg.split(",") if s.strip()]
    return list(cfg.get("seasons") or [cfg["season"]])


def main_online(args):
    with open(os.path.join(ROOT, "config", "online.json")) as f:
        cfg = json.load(f)
    seasons = online_seasons(args.season, cfg)
    season = seasons[0]
    try:
        project = Project(args.target)
        if args.set_aside:
            if ":" not in args.set_aside and len(seasons) > 1:
                print("Give the game as season:id (for example nba-2027:401700000) when the robot runs several seasons.")
                return 1
            game = args.set_aside if ":" in args.set_aside else f"{season}:{args.set_aside}"
            project.rpc("robot_set_aside", p_game=game, p_reason=args.reason)
            print(f"Set aside {game}: the day's other games will pay on the next run.")
            return 0
        accept = None
        if args.pay_as_is:
            season, _, espn_id = args.pay_as_is.partition(":")
            if not (espn_id and args.problem and (args.reason or "").strip()):
                print("Give the game as season:id, and both --problem and --reason.")
                return 1
            held = project.select("games", id=f"eq.{args.pay_as_is}")
            if not held or held[0]["processed_at"] or not held[0]["set_aside_at"]:
                print(f"{args.pay_as_is} isn't a game that is set aside and unpaid. Nothing was done.")
                return 1
            project.rpc("robot_set_aside", p_game=args.pay_as_is, p_reason=f"Pay as is ({args.reason}): {args.problem}")
            seasons, accept = [season], {espn_id: args.problem}
    except OnlineError as e:
        print(f"Supabase said: {e}")
        return 1
    now = as_of(args.as_of) if args.as_of else datetime.now(timezone.utc)
    print(f"Online robot: {args.target} project, season{'s' if len(seasons) > 1 else ''} {', '.join(seasons)}, "
          f"as of {now:%Y-%m-%d %H:%M} UTC.")
    code = robot.run_all(project, seasons, now, offline=args.offline, quiet=args.quiet,
                         rosters=not (args.offline or args.as_of), hold_bad=bool(cfg.get("hold_bad_games")), accept=accept,
                         off_by_one=cfg.get("pay_off_by_one") or ())
    if accept:
        paid = project.select("games", id=f"eq.{args.pay_as_is}")[0]["processed_at"]
        print(f"{args.pay_as_is}: " + ("paid." if paid else "NOT paid; its problem now isn't the one given, or the run "
                                       "stopped before it. It is still set aside."))
        code = code if paid else 1
    return code


def write_hand_checks(conn, weeks, save):
    """One hand-check workbook per week touched by this run (written once, after the last day, to stay quick)."""
    from tools import hand_check  # needs openpyxl, which the online robot (GitHub) doesn't have
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(save))), "checks")
    for week in weeks:
        try:
            path = hand_check.write_week(conn, week, out)
            if path and hand_check.recalculate(path):
                lines, bad = hand_check.results(path)
                print(f"Hand check, week {week}: {os.path.relpath(path, ROOT)} ({lines} lines, "
                      + (f"{bad} MISMATCHES, look at them)" if bad else "all match)"))
            elif path:
                print(f"Hand check, week {week}: {os.path.relpath(path, ROOT)} (not recalculated; Excel will do it)")
        except Exception as e:  # the books are already safe; a workbook problem must not hide the night's report
            print(f"Hand check for week {week} failed: {e}")


if __name__ == "__main__":
    main()
