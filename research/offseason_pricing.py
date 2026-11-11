"""Offseason pricing study (read-only; writes nothing). See OFFSEASON_PRICING_FINDINGS.md.

Justin's idea (11 Nov 2026): instead of settling an athlete when his team's season ends, keep him listed and move his
fair value to a discounted value of his next-season projection, based on the time left until next season.

This script models that offline:
  1. Backtest on past seasons (data/*.csv): the in-season fair value at an athlete's last game, his next-season
     starting price (the same starting_book rule that prices every new season), and the offseason price
     = next-season price / 1.02 ^ (weeks to next opening day), capped at the final fair value (the price may fall
     at the season end, never rise). How big is the drop at the season's end?
  2. Today's NFL save (save/game.sqlite, read-only) with next season projected from 2026's box scores so far
     (cached in data/espn_nfl_2026/, weeks played so far only).
  3. The price path from the last game to the next kickoff.
  4. Gaming the drop: a $10,000 NFL holding at the last game under four rules.
  5. Strategy bots in a 1 Dec 2026 - 31 Mar 2027 league under the same four rules.

Rules compared:
  A  today:   fair value frozen after the last game (pays nothing, keeps its price)
  D  settle:  holders paid final fair value in cash, athlete delisted (SEASON_END_FINDINGS.md; Justin declined)
  E  drop:    Justin's idea as worded: price falls to the discounted next-season value, nothing else
  F  drop + payout: same price fall, but each holder is paid the fall (final fair value - offseason value) in cash

Run from sports-exchange/:  python3 research/offseason_pricing.py
"""
import datetime as dt
import glob
import gzip
import json
import os
import sqlite3
import statistics as st
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from engine import pricing  # noqa: E402
from adapters import espn_nfl  # noqa: E402

D = dt.date.fromisoformat
ECON = json.load(open(os.path.join(ROOT, "config", "economy.json")))
Y = ECON["weekly_yield"]
SPREAD = ECON["market_maker"]["spread"]
BUY, SELL = 1 + SPREAD / 2, 1 - SPREAD / 2
REALISED = 0.95        # in-season dividends paid / promised (workbook backtests 79-94%, this season's price check ~0.98)

# Last regular-season game -> next season's opening day. Past dates from the leagues' calendars; 2027 dates are
# estimates (NFL: Thursday after Labor Day; NBA/NHL: usual October openers). One week off moves a price 2%.
GAPS = {
    ("NFL", 2024): ("2025-01-05", "2025-09-04"),
    ("NFL", 2025): ("2026-01-04", "2026-09-09"),
    ("NFL", 2026): ("2027-01-10", "2027-09-09"),
    ("NBA", 2025): ("2025-04-13", "2025-10-21"),
    ("NBA", 2026): ("2026-04-12", "2026-10-20"),
    ("NBA", 2027): ("2027-04-11", "2027-10-19"),
    ("NHL", 2025): ("2025-04-17", "2025-10-07"),
    ("NHL", 2026): ("2026-04-16", "2026-10-06"),
    ("NHL", 2027): ("2027-04-15", "2027-10-05"),
}
PAIRS = {"NFL": [(2023, 2024), (2024, 2025)], "NBA": [(2024, 2025), (2025, 2026)], "NHL": [(2024, 2025), (2025, 2026)]}


def weeks(a, b):
    return (D(b) - D(a)).days / 7


def discount(wks):
    return (1 + Y) ** -wks


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def project(book, econ, sport, rows):
    """Next-season price for any athlete from this season's rows, by the starting_book rule. Listed athletes get their
    book price; anyone else (fell out of the top N, too few games) the same formula with the book's rate and group
    averages. None if he didn't play at all."""
    listed = {a["id"]: a["price"] for a in book["athletes"]}
    groups = pricing.sport_groups(econ, sport)
    w = econ["sports"][sport]["scoring"]
    out = {}
    for r in rows:
        gp = float(r["gp"])
        if r["id"] in listed:
            out[r["id"]] = (listed[r["id"]], True)
        elif gp >= 1:
            g = pricing.group_of(sport, r["pos"])
            ppg = pricing.score(r, w) / gp
            leaned = (1 - groups[g]["lean"]) * ppg + groups[g]["lean"] * book["group_avg"][g]
            out[r["id"]] = (pricing.fair_value(leaned * groups[g]["repeat"], book["rate"], econ, sport), False)
    return out


def season_end_rows(sport, before, season):
    """Each athlete listed for `season` (priced on `before`): fair value after his last game (group multiplier 1),
    next-season price, and whether he is in next season's top N."""
    econ = ECON
    sp = econ["sports"][sport]
    k = econ["live"]["blend_games"]
    prior = pricing.load_csv(os.path.join(ROOT, "data", f"{sport.lower()}_{before}.csv"))
    now = pricing.load_csv(os.path.join(ROOT, "data", f"{sport.lower()}_{season}.csv"))
    book_then = pricing.starting_book(prior, econ, sport)
    book_next = pricing.starting_book(now, econ, sport)
    nxt = project(book_next, econ, sport, now)
    by_id = {r["id"]: r for r in now}
    out = []
    for a in book_then["athletes"]:
        r = by_id.get(a["id"])
        pts = pricing.score(r, sp["scoring"]) if r else 0.0
        ptg = (k * a["prior_ptg"] + max(0.0, pts)) / (k + sp["games"])
        fv_end = pricing.fair_value(ptg, book_then["rate"], econ, sport)
        p_next, on_list = nxt.get(a["id"], (None, False))
        out.append({"id": a["id"], "name": a["name"], "start": a["price"], "fv_end": fv_end,
                    "p_next": p_next, "on_list": on_list})
    return out


def summarise(rows, d):
    have = [r for r in rows if r["p_next"] is not None]
    c = [r["p_next"] * d / r["fv_end"] for r in have]
    fv = st.mean(r["fv_end"] for r in rows)
    nx = st.mean(r["p_next"] for r in have)
    return {"n": len(rows), "missing": len(rows) - len(have), "off_list": sum(1 for r in have if not r["on_list"]),
            "fv_end": fv, "p_next": nx, "next_vs_end": nx / st.mean(r["fv_end"] for r in have),
            "keep_mean": st.mean(c), "keep_p10": pct(c, .1), "keep_p50": pct(c, .5), "keep_p90": pct(c, .9),
            "keep_dollar": sum(min(r["p_next"] * d, r["fv_end"]) for r in have) / sum(r["fv_end"] for r in have),
            "jump_up": sum(1 for x in c if x > 1), "max_up": max(c)}


# ---------------------------------------------------------------- part 2: today's NFL save
def nfl_2026_rows(conn):
    """2026 season-to-date totals for every NFL skill player, from the cached box scores of games already paid."""
    paid = {r[0] for r in conn.execute("SELECT id FROM games WHERE processed_at IS NOT NULL")}
    pos = {}
    for f in ("nfl_2023.csv", "nfl_2024.csv", "nfl_2025.csv", "nfl_preseason_2026.csv", "listed_nfl_2026.csv"):
        for r in pricing.load_csv(os.path.join(ROOT, "data", f)):
            pos[r["id"]] = r["pos"]
    for r in conn.execute("SELECT id, pos FROM athletes"):
        pos[r[0]] = r[1]
    tot, used = {}, 0
    for path in glob.glob(os.path.join(ROOT, "data", "espn_nfl_2026", "game_*.json.gz")):
        gid = os.path.basename(path)[5:-8]
        if gid not in paid:
            continue
        used += 1
        with gzip.open(path, "rt") as fh:
            g = espn_nfl.parse_game(json.load(fh))
        for aid, ln in g["lines"].items():
            t = tot.setdefault(aid, {"id": aid, "name": ln["name"], "team": ln["team"], "gp": 0,
                                     **{k: 0.0 for k in espn_nfl.STAT_KEYS}})
            t["gp"] += 1
            t["team"] = ln["team"]
            for k in espn_nfl.STAT_KEYS:
                t[k] += float(ln[k] or 0)
    guessed = 0
    for t in tot.values():
        if t["id"] in pos:
            t["pos"] = pos[t["id"]]
        else:   # not in any list we have: guess from what he did most
            guessed += 1
            t["pos"] = "QB" if t["pass_yd"] > 100 else ("RB" if t["rush_yd"] > t["rec_yd"] else "WR")
    return list(tot.values()), used, len(paid), guessed


def main():
    print(f"Weekly yield {Y:.0%}; market maker buys at fair value x {SELL:.2f}, sells at x {BUY:.2f}; "
          f"in-season dividends assumed {REALISED:.0%} of promise\n")

    # ---- 1. backtest
    print("1. Backtest: the drop at season end if the price goes to next-season price / 1.02^weeks")
    print("   sport season  athletes  gap wks  discount  fair value at end  next-season price  next/end  "
          "kept (mean, p10/p50/p90, per $ capped)  off next list  didn't play  price would rise (max)")
    keep_by_sport = {}
    for sport, prs in PAIRS.items():
        for before, season in prs:
            a, b = GAPS[(sport, season)]
            w = weeks(a, b)
            d = discount(w)
            s = summarise(season_end_rows(sport, before, season), d)
            keep_by_sport.setdefault(sport, []).append(s["keep_dollar"])
            print(f"   {sport} {season}  {s['n']:>8}  {w:7.1f}  {d:8.3f}  ${s['fv_end']:16.2f}  ${s['p_next']:16.2f}"
                  f"  {s['next_vs_end']:8.2f}  {s['keep_mean']:.2f}, {s['keep_p10']:.2f}/{s['keep_p50']:.2f}/"
                  f"{s['keep_p90']:.2f}, {s['keep_dollar']:.2f}  {s['off_list']:>13}  {s['missing']:>11}  "
                  f"{s['jump_up']:>3} ({s['max_up']:.1f}x)")

    # ---- 2. today's NFL save
    conn = sqlite3.connect(f"file:{os.path.join(ROOT, 'save', 'game.sqlite')}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT * FROM meta")}
    econ = json.loads(meta["economy"])
    rows, used, paid, guessed = nfl_2026_rows(conn)
    played = max(r["gp"] for r in rows)
    econ2 = json.loads(json.dumps(econ))
    econ2["sports"]["NFL"]["min_games"] = max(1, round(econ["sports"]["NFL"]["min_games"] * played / 17))
    book = pricing.starting_book(rows, econ2, "NFL")
    nxt = project(book, econ2, "NFL", rows)
    a, b = GAPS[("NFL", 2026)]
    w26 = weeks(a, b)
    d26 = discount(w26)
    ath = [dict(r) for r in conn.execute("SELECT id, ticker, name, fair_value FROM athletes ORDER BY fair_value DESC")]
    have = [x for x in ath if x["id"] in nxt]
    for x in have:
        x["p_next"], x["on"] = nxt[x["id"]]
        x["p_off"] = min(x["p_next"] * d26, x["fair_value"])    # capped: the price never rises at the season end
    keep = [x["p_off"] / x["fair_value"] for x in have]
    up = sum(1 for x in have if x["p_next"] * d26 > x["fair_value"])
    keep_d = sum(x["p_off"] for x in have) / sum(x["fair_value"] for x in have)
    print(f"\n2. Today's NFL save: {len(ath)} listed; next season projected from {used}/{paid} paid games' box scores"
          f" (min games scaled to {econ2['sports']['NFL']['min_games']}; {guessed} positions guessed)")
    print(f"   Gap {a} -> {b}: {w26:.1f} weeks, discount {d26:.3f}. Next-season rate ${book['rate']:.4f}/pt "
          f"(this season ${float(meta['rate']):.4f})")
    print(f"   Mean fair value today ${st.mean(x['fair_value'] for x in ath):.2f}; mean next-season price "
          f"${st.mean(x['p_next'] for x in have):.2f}; mean offseason price ${st.mean(x['p_off'] for x in have):.2f}")
    print(f"   Kept at the drop: mean {st.mean(keep):.2f}, p10 {pct(keep, .1):.2f}, p50 {pct(keep, .5):.2f}, "
          f"p90 {pct(keep, .9):.2f}, per $ {keep_d:.2f}; capped (would rise): {up}; off next season's top 120: "
          f"{sum(1 for x in have if not x['on'])}; no 2026 games: {len(ath) - len(have)}")
    print("   Five priciest today:  ticker  fair value  next season  offseason  payout under F")
    for x in have[:5]:
        print(f"     {x['ticker']:>6}  ${x['fair_value']:9.2f}  ${x['p_next']:10.2f}  ${x['p_off']:8.2f}  "
              f"${x['fair_value'] - x['p_off']:8.2f}")

    # ---- 3. price path for the average NFL athlete
    fv = st.mean(x["fair_value"] for x in have)
    pn = st.mean(x["p_next"] for x in have)
    print(f"\n3. Price path, average NFL athlete (fair value ${fv:.2f} at the last game, next season ${pn:.2f})")
    for label, day in (("after last game", a), ("1 Feb", "2027-02-01"), ("league end 31 Mar", "2027-03-31"),
                       ("1 Jun", "2027-06-01"), ("1 Aug", "2027-08-01"), ("kickoff", b)):
        p = pn * discount(weeks(day, b))
        print(f"   {label:>18} {day}: ${p:6.2f} ({p / fv:.0%} of the last in-season price)")
    for sport in ("NBA", "NHL"):
        a2, b2 = GAPS[(sport, 2027)]
        print(f"   {sport} 2026-27: {a2} -> {b2}, {weeks(a2, b2):.1f} weeks, discount {discount(weeks(a2, b2)):.3f}; "
              f"kept per $ in the backtests: {', '.join(f'{k:.2f}' for k in keep_by_sport[sport])}")

    # ---- 4. gaming the drop: $10,000 of NFL at fair value just before the last game
    c = keep_d
    last_div = Y * econ["live"]["promise_by_week"][-1] * REALISED
    wl = weeks(a, "2027-03-31")
    g_end, g_kick = (1 + Y) ** wl, (1 + Y) ** w26
    V = 10000.0
    print(f"\n4. $10,000 of NFL at fair value before the last game (kept fraction {c:.2f}, last dividend "
          f"{last_div:.2%}); value at league end (31 Mar, {wl:.1f} wks) / next kickoff")
    hold = {
        "A today": (V * (1 + last_div), V * (1 + last_div)),
        "D settle": (V * (1 + last_div), V * (1 + last_div)),
        "E drop": (V * (last_div + c * g_end), V * (last_div + c * g_kick)),
        "F drop + payout": (V * (last_div + (1 - c) + c * g_end), V * (last_div + (1 - c) + c * g_kick)),
    }
    # sell to the market maker before the last kickoff, buy the same shares back after the overnight update
    game = {
        "A today": (V * (SELL - BUY + 1), V * (SELL - BUY + 1)),
        "D settle": (None, None),
        "E drop": (V * SELL / BUY * g_end, V * SELL / BUY * g_kick),     # all proceeds back into the cheap shares
        "F drop + payout": (V * (SELL - BUY * c + c * g_end), V * (SELL - BUY * c + c * g_kick)),
    }
    print("   rule              hold through            sell before, buy back after    edge for the seller")
    for r in hold:
        h, s = hold[r], game[r]
        if s[0] is None:
            print(f"   {r:<17} ${h[0]:8,.0f} / ${h[1]:8,.0f}   (delisted: nothing to buy back)")
        else:
            print(f"   {r:<17} ${h[0]:8,.0f} / ${h[1]:8,.0f}   ${s[0]:8,.0f} / ${s[1]:8,.0f}          "
                  f"{s[0] - h[0]:+8,.0f} / {s[1] - h[1]:+8,.0f}")

    # ---- 5. strategy bots in a 1 Dec - 31 Mar league
    start, end = "2026-12-01", "2027-03-31"
    nfl_weeks = [(r["week"], r["d"]) for r in conn.execute(
        "SELECT week, MIN(day) d FROM games WHERE day >= ? GROUP BY week ORDER BY week", (start,))]
    promise = econ["live"]["promise_by_week"]
    nfl_divs = [Y * promise[wk - 1] * REALISED for wk, _ in nfl_weeks]
    w_in = weeks(start, end)            # NBA/NHL in season all league
    w_after = weeks(a, end)             # after the NFL's last game
    w_before = weeks(start, a)
    other_rate = Y * REALISED
    third = 100000 / 3
    print(f"\n5. Bots in a {start} to {end} league, $100,000, a third in each sport on day one (bought at x{BUY:.2f}). "
          f"NFL weeks {nfl_weeks[0][0]}-{nfl_weeks[-1][0]}; NBA/NHL pay {other_rate:.2%}/wk for {w_in:.1f} wks; "
          f"dividends kept as cash. Net worth at fair value (008).")

    def run(rule, bot):
        nfl = third / BUY                         # fair value of the NFL holding
        other = 2 * third / BUY                   # fair value of the NBA/NHL holding
        cash = other * other_rate * w_before + nfl * sum(nfl_divs[:-1])   # dividends up to the NFL's last game
        frozen = stub = moved = 0.0               # moved: NFL money freed at the season end (cash)
        if rule == "E drop" and bot in ("rotator", "seam gamer"):
            moved = nfl * SELL                    # sold to the market maker before the last kickoff
        else:
            cash += nfl * nfl_divs[-1]
            if rule == "A today":
                frozen = nfl
            elif rule == "D settle":
                moved = nfl
            elif rule == "E drop":
                stub = nfl * c
            else:
                moved, stub = nfl * (1 - c), nfl * c
            if bot == "rotator":                  # sell what's left of NFL, if anything still trades
                moved += (frozen + stub) * SELL
                frozen = stub = 0.0
        if bot == "rotator":
            other += moved / BUY
            moved = 0.0
        elif bot == "seam gamer" and rule == "E drop":
            stub += moved / BUY                   # buys the same athletes back, cheap
            moved = 0.0
        elif bot == "stub parker" and rule in ("E drop", "F drop + payout"):
            stub += (moved + other * SELL) / BUY  # everything but old dividends into offseason NFL
            moved = other = 0.0
        cash += moved + other * other_rate * w_after
        stub *= (1 + Y) ** w_after
        return cash + other + frozen + stub

    bots = ["casual (holds)", "rotator", "seam gamer", "stub parker"]
    print("   rule              " + "".join(f"{b:>17}" for b in bots))
    for rule in ("A today", "D settle", "E drop", "F drop + payout"):
        print(f"   {rule:<17} " + "".join(f"${run(rule, b):15,.0f} " for b in bots))
    print("   (seam gamer acts only under E; stub parker only under E/F: elsewhere they hold like the casual bot.)")
    for r_ in (0.95, 1.0):
        print(f"   Parking in offseason NFL vs staying in NBA/NHL, {w_after:.1f} wks, in-season paying {r_:.0%} of "
              f"promise: stub {((1 + Y) ** w_after - 1):.1%} certain vs {Y * r_ * w_after:.1%} expected "
              f"(dividends not reinvested), {((1 + Y * r_) ** w_after - 1):.1%} if reinvested")


if __name__ == "__main__":
    main()
