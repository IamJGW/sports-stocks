"""Season-end fair value study and the WR/TE re-check (read-only; writes nothing).

Opens the solo NFL save read-only, takes today's fair values and the save's schedule, and models what fair value does
as an athlete's games remaining fall to zero under three rules:

  A  today's rule: price = expected weekly dividend / weekly yield, with no idea how many games are left.
  B  price = the dividends still expected this season (a "runs out" price with nothing after the season).
  D  today's in-season price, plus a settlement: after his team's last game, holders are paid shares x final fair
     value in cash and the athlete is delisted.

Then it re-checks WR/TE two ways: the engine's own group re-check (prior promise, through each week; week 9 is
partial until Monday night's game is processed), and a price check (dividends paid against what the fair value the
night before promised).

Run from sports-exchange/:  python3 research/season_end.py
"""
import datetime as dt
import json
import os
import sqlite3
import statistics as st
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from engine import nightly, pricing  # noqa: E402

LEAGUE_END = dt.date(2027, 3, 31)   # "say, December to March" (PROJECT_PLAN.md, Seasons)


def main():
    conn = sqlite3.connect(f"file:{os.path.join(ROOT, 'save', 'game.sqlite')}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    meta = {r["key"]: json.loads(r["value"]) if r["key"] != "season" else r["value"]
            for r in conn.execute("SELECT * FROM meta")}
    econ, rate = meta["economy"], meta["rate"]
    sp = econ["sports"]["NFL"]
    W, G, y = sp["weeks"], sp["games"], econ["weekly_yield"]
    K = econ["live"]["blend_games"]
    promise = econ["live"]["promise_by_week"]
    to_price = G * rate / W / y          # $ of fair value per expected point per team game

    print(f"Save: rate ${rate:.5f} per point per share; {W} weeks, {G} games, weekly yield {y:.0%}")
    print(f"Promise by week sums to {sum(promise):.2f} over {len(promise)} weeks; weeks 10-18 sum to "
          f"{sum(promise[9:]):.2f}")

    # ---- 1. How much one game's points move the price, by games played (today's rule)
    print("\n1. Price move per fantasy point in a game, by his team's games played after it (today's rule)")
    print("   " + "  ".join(f"g{n}:${to_price / (K + n):.2f}" for n in (1, 5, 9, 13, 17)))

    # ---- 2. Remaining schedule from the save
    left = {}            # team -> [(week, day)] unplayed games
    last_day = {}
    for g in conn.execute("SELECT * FROM games ORDER BY day"):
        for t in (g["home"], g["away"]):
            last_day[t] = max(last_day.get(t, ""), g["day"])
            if g["processed_at"] is None:
                left.setdefault(t, []).append((g["week"], g["day"]))
    final = max(last_day.values())
    print(f"\n2. Save schedule: last regular-season game day {final}; playoff games in save: "
          f"{conn.execute('SELECT COUNT(*) FROM games WHERE playoff = 1').fetchone()[0]}")
    wk_dates = conn.execute("SELECT week, MIN(day) a, MAX(day) b, COUNT(*) n FROM games WHERE week >= 17 "
                            "GROUP BY week").fetchall()
    for r in wk_dates:
        print(f"   week {r['week']}: {r['n']} games, {r['a']} to {r['b']}")
    dead_weeks = (LEAGUE_END - dt.date.fromisoformat(final)).days / 7
    print(f"   Weeks from the last NFL game to a league ending {LEAGUE_END}: {dead_weeks:.1f}")

    # ---- 3. Today's fair value vs dividends still expected this season
    ath = [dict(r) for r in conn.execute("SELECT * FROM athletes")]
    rows = []
    for a in ath:
        ptg = a["fair_value"] / to_price
        games = left.get(a["team"], [])
        flat = ptg * rate * len(games)
        curve = sum(ptg * rate * promise[w - 1] for w, _ in games)
        rows.append((a, len(games), flat, curve))
    fv_tot = sum(a["fair_value"] for a, *_ in rows)
    print(f"\n3. Listed NFL athletes: {len(rows)}; mean fair value ${fv_tot / len(rows):.2f}")
    print(f"   Team games left (incl. tonight's): " +
          ", ".join(f"{n}: {sum(1 for r in rows if r[1] == n)}" for n in sorted({r[1] for r in rows})))
    print(f"   Dividends still expected this season / fair value, all listed: flat "
          f"{sum(r[2] for r in rows) / fv_tot:.1%}, with the week curve {sum(r[3] for r in rows) / fv_tot:.1%}")
    print(f"   Same at the season start (17 games, flat): {17 * rate / to_price:.1%} "
          f"= 17 x W x y / G")

    # ---- 4. Week-by-week path for the average athlete (scores exactly his expectation, so A's price is flat)
    print("\n4. Average listed athlete, $ per share, if he scores exactly what is expected each week")
    print("   week  games_left  price_A  price_B  div_that_week  holder_A_week  holder_B_week")
    ptg_avg = (fv_tot / len(rows)) / to_price
    pA = ptg_avg * to_price
    for w in range(10, 19):
        gl = 19 - w                                       # one game a week, no bye, for the average athlete
        rem = sum(ptg_avg * rate * promise[x - 1] for x in range(w, 19))
        rem_next = sum(ptg_avg * rate * promise[x - 1] for x in range(w + 1, 19))
        d = ptg_avg * rate * promise[w - 1]
        print(f"   {w:>4}  {gl:>10}  {pA:>7.2f}  {rem:>7.2f}  {d:>13.2f}  {d / pA:>12.2%}  "
              f"{(d + rem_next - rem) / rem:>12.2%}")
    print(f"   After week 18: A stays at ${pA:.2f} and pays $0 a week; B is $0.00; D pays out ${pA:.2f} cash.")
    print(f"   Switching to B today would cut the listed NFL total from ${fv_tot:,.0f} to "
          f"${sum(r[3] for r in rows):,.0f} per share-of-each ({sum(r[3] for r in rows) / fv_tot - 1:.0%}).")
    # A dollar in NFL bought at the start of week 10 and held to the league's end
    divs = sum(ptg_avg * rate * promise[x - 1] for x in range(10, 19))
    print(f"   $1 of the average NFL athlete bought at the start of week 10 and held to {LEAGUE_END}:\n"
          f"     A: dividends {divs / pA:.1%}, price unchanged, then a frozen share that pays nothing\n"
          f"     B: bought at ${sum(ptg_avg * rate * promise[x - 1] for x in range(10, 19)):.2f}, dividends equal the price, "
          f"which falls to $0: 0.0% by construction\n"
          f"     D: dividends {divs / pA:.1%}, then ${pA:.2f} cash per share after the last game")
    print(f"   The same $1 at the designed {y:.0%} a week for the {dead_weeks:.1f} weeks after the NFL ends "
          f"would earn {(1 + y) ** dead_weeks - 1:.1%} (compounded) or {y * dead_weeks:.1%} (simple) more in NBA/NHL.")

    # ---- 5. The solo save's own holdings
    held = conn.execute("SELECT athlete_id, SUM(shares) n FROM trades GROUP BY player, athlete_id HAVING n > 0"
                        ).fetchall()
    val = sum(r["n"] * next(a["fair_value"] for a in ath if a["id"] == r["athlete_id"]) for r in held)
    print(f"\n5. Solo save: {len(held)} holding(s), {sum(r['n'] for r in held)} shares, ${val:,.2f} at fair value")

    # ---- 6. WR/TE re-check
    print("\n6a. Engine group re-check (paid / promised by the prior, through each week)")
    checks = conn.execute("SELECT * FROM group_checks ORDER BY week, grp").fetchall()
    prev = {}
    for r in checks:
        a0, p0 = prev.get(r["grp"], (0, 0))
        wk = (r["actual"] - a0) / (r["promised"] - p0)
        prev[r["grp"]] = (r["actual"], r["promised"])
        if r["week"] >= 5:
            print(f"   week {r['week']} {r['grp']:<10} through-week {r['ratio']:.3f}  that week alone {wk:.3f}  "
                  f"multiplier after {r['multiplier']:.4f}")
    mult = {r["name"]: r["multiplier"] for r in conn.execute("SELECT * FROM groups")}
    so_far = nightly.season_so_far(conn, through_week=9, promise_by_week=promise)
    unplayed9 = conn.execute("SELECT COUNT(*) FROM games WHERE week = 9 AND processed_at IS NULL").fetchone()[0]
    print(f"   Week 9 so far ({unplayed9} game still to play), not written anywhere:")
    for grp in sorted(mult):
        act = pro = 0.0
        for a in ath:
            if a["grp"] == grp:
                _, pts, pg = so_far[a["id"]]
                act += pts
                pro += a["prior_ptg"] * pg
        a0, p0 = prev[grp]
        new, ratio = pricing.recheck(mult[grp], 9, act, pro, econ)
        print(f"   week 9 {grp:<10} through-week {ratio:.3f}  that week alone {(act - a0) / (pro - p0):.3f}  "
              f"multiplier would go {mult[grp]:.4f} -> {new:.4f}")

    print("\n6b. Price check: dividends paid / dividends the night-before fair value promised, by group")
    fv_hist = {}
    for r in conn.execute("SELECT day, athlete_id, fair_value FROM fair_values"):
        fv_hist.setdefault(r["athlete_id"], []).append((r["day"], r["fair_value"]))
    for v in fv_hist.values():
        v.sort()
    grp_of = {a["id"]: a["grp"] for a in ath}
    start = {a["id"]: a["start_price"] for a in ath}
    tally = {}
    paid = {(r["game_id"], r["athlete_id"]): r["per_share"] for r in conn.execute("SELECT * FROM payouts")}
    line_team = {(r["game_id"], r["athlete_id"]): r["team"] for r in conn.execute("SELECT * FROM stat_lines")}
    for g in conn.execute("SELECT * FROM games WHERE processed_at IS NOT NULL"):
        for a in ath:
            team = line_team.get((g["id"], a["id"]), a["team"])
            if team not in (g["home"], g["away"]):
                continue
            before = [fv for d, fv in fv_hist.get(a["id"], []) if d < g["day"]]
            fv = before[-1] if before else start[a["id"]]
            t = tally.setdefault((a["grp"], g["week"]), [0.0, 0.0, 0])
            t[0] += paid.get((g["id"], a["id"]), 0.0)          # a game he sat out pays 0
            t[1] += fv * y * W / G * promise[g["week"] - 1]   # what his price promised for that team game
            t[2] += 1
    for grp in sorted(mult):
        cells, a_tot, p_tot = [], 0.0, 0.0
        for w in range(1, 10):
            t = tally.get((grp, w))
            if t:
                cells.append(f"w{w} {t[0] / t[1]:.2f}")
                a_tot += t[0]
                p_tot += t[1]
        late = [tally[(grp, w)] for w in range(6, 10) if (grp, w) in tally]
        print(f"   {grp:<10} " + " ".join(cells) + f" | weeks 1-9 {a_tot / p_tot:.3f}, weeks 6-9 "
              f"{sum(t[0] for t in late) / sum(t[1] for t in late):.3f}")
    print("   (Every listed athlete whose team played counts, a game he sat out as $0. Team is his box-score\n"
          "    team that game, else today's team.)")

if __name__ == "__main__":
    main()
