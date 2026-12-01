"""Check every index unit update and unit dividend in a project, from the stored rows alone. Reads only.

  python3 tools/index_check.py test            every season with indexes
  python3 tools/index_check.py live --season nfl-2026
  python3 tools/index_check.py live --watch    only the indexes outside the usual range (the daily games cycle)

For each index and each overnight update after its listing (index_updates seq 2, 3, ...), with the weights it held
before (seq - 1) and recomputed here in Python (engine/indexes.step):
  - NAV: the update's NAV = sum of (shares per unit x member's fair value that day); with no members, unchanged.
  - dividends: each of the update's games pays per unit = sum of (shares per unit x member's per-share payout).
  - weights: each member's share of the unit follows his fair value, none above the cap (engine/indexes.shares).
  - flags (not problems): any index whose NAV is outside the usual range (config/divisions.json watch_nav).
  - every unit holder at each game's kickoff, in every league paying that day, was paid units x per unit, rounded
    once to the cent, and nobody else was paid. Holdings are counted here from the trades.
Prints what it checked and every mismatch; exit 1 when there is any.
"""
import argparse
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from engine import indexes as I  # noqa: E402
from engine.online import Project  # noqa: E402

TOL = 1e-9


def close(a, b):
    return abs(a - b) <= TOL * max(1.0, abs(b))


def ts(text):
    """A database time as comparable text (UTC, to the microsecond)."""
    import re
    from datetime import datetime, timezone
    m = re.match(r"(.{19})(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$", text)
    frac = (m.group(2) or "").ljust(6, "0")[:6]
    zone = (m.group(3) or "+00:00").replace("Z", "+00:00")
    t = datetime.fromisoformat(f"{m.group(1)}.{frac}{zone}")
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")


def check_season(p, season, log=print):
    idx = p.select("athletes", season_id=f"eq.{season}", index_group="not.is.null", order="id")
    if not idx:
        return [], 0
    ups = defaultdict(dict)
    for u in p.select("index_updates", index_id=f"like.{season}:*", order="index_id,seq"):
        ups[u["index_id"]][u["seq"]] = u
    wts = defaultdict(dict)
    for w in p.select("index_weights", index_id=f"like.{season}:*"):
        wts[(w["index_id"], w["seq"])][w["athlete_id"]] = w["shares_per_unit"]
    games = {g["id"]: g for g in p.select("games", season_id=f"eq.{season}")}
    by_moment, moments = defaultdict(list), defaultdict(set)
    for g in games.values():
        if g["processed_at"]:
            by_moment[ts(g["processed_at"])].append(g["id"])
            moments[g["day"]].add(ts(g["processed_at"]))
    pays = defaultdict(dict)                                  # game -> athlete -> per share
    for r in p.select("payouts", game_id=f"like.{season}:*"):
        pays[r["game_id"]][r["athlete_id"]] = r["per_share"]
    fv = {}                                                   # (day, athlete) -> fair value
    for r in p.select("fair_values", athlete_id=f"like.{season}:*"):
        fv[(r["day"], r["athlete_id"])] = r["fair_value"]
    markets = [m for m in p.select("markets", seasons=f"cs.{{{season}}}")]
    trades = defaultdict(list)                                # (market, index) -> trades
    for m in markets:
        for t in p.select("trades", market_id=f"eq.{m['id']}", athlete_id=f"like.{season}:ix-*", order="at,id"):
            trades[(m["id"], t["athlete_id"])].append(t)
    paid = {}
    for m in markets:
        for d in p.select("dividends", market_id=f"eq.{m['id']}", athlete_id=f"like.{season}:ix-*"):
            paid[(d["market_id"], d["game_id"], d["athlete_id"], d["member_id"])] = (d["shares"], d["cents"])

    problems, n_updates, n_divs, skipped = [], 0, 0, 0
    expected = {}
    for x in idx:
        for seq in sorted(ups[x["id"]]):
            if seq == 1:
                continue
            u, prev = ups[x["id"]][seq], ups[x["id"]][seq - 1]
            w = wts.get((x["id"], seq - 1), {})
            day = u["day"]
            if day is None:
                # A reweight between updates (tools/index_reweight.py): no games, so the NAV must not move. Its
                # weights were checked by the database when they went in.
                n_updates += 1
                if not close(u["nav"], prev["nav"]):
                    problems.append(f"{x['ticker']} reweight {seq}: NAV {prev['nav']} became {u['nav']}")
                if len(wts.get((x["id"], seq), {})) != u["members"]:
                    problems.append(f"{x['ticker']} reweight {seq}: weights don't match {u['members']} members")
                continue
            fair = {a: fv[(day, a)] for a in set(w) | set(wts.get((x["id"], seq), {}))}
            gids = by_moment.get(ts(u["at"]), [])
            if not gids:
                problems.append(f"{x['ticker']} update {seq}: no games processed at {u['at']}")
                continue
            nav, divs, _ = I.step(w, prev["nav"], fair, {gid: pays[gid] for gid in gids}, [])
            n_updates += 1
            new = wts.get((x["id"], seq), {})
            if len(new) != u["members"]:
                problems.append(f"{x['ticker']} {day}: {len(new)} weights for {u['members']} members")
            if len(moments[day]) > 1:
                # The day was processed at more than one moment (a set-aside game paid later, or the online tests'
                # pretend days): fair_values keeps only its last values, so NAV and weights can't be rechecked here.
                # robot_index_day checked them when they went in.
                skipped += 1
            elif not close(u["nav"], nav):
                problems.append(f"{x['ticker']} {day}: NAV stored {u['nav']}, weights give {nav}")
            elif any(not close(s * fair[a], u["nav"] * want) for a, s in new.items()
                     for want in [I.shares(fair, list(new)).get(a, 0)]):
                problems.append(f"{x['ticker']} {day}: new weights aren't fair-value weights capped at "
                                f"{I.MAX_WEIGHT:.0%}")
            for gid in gids:
                got = pays[gid].get(x["id"])
                want = divs.get(gid)
                if (got is None) != (want is None) or (got is not None and not close(got, want)):
                    problems.append(f"{x['ticker']} {gid}: unit payout stored {got}, weights give {want}")
                if want is None:
                    continue
                # Holdings at kickoff, counted when it was paid (the online tests pay pretend days ahead of time).
                kick = min(ts(games[gid]["kickoff"]), ts(games[gid]["processed_at"]))
                for m in markets:
                    if not m["starts_on"] <= games[gid]["day"] <= m["ends_on"]:
                        continue
                    held = defaultdict(int)
                    for t in trades[(m["id"], x["id"])]:
                        if ts(t["at"]) >= kick:
                            break
                        if t["buyer_id"]:
                            held[t["buyer_id"]] += t["shares"]
                        if t["seller_id"]:
                            held[t["seller_id"]] -= t["shares"]
                    for member, units in held.items():
                        if units > 0:
                            expected[(m["id"], gid, x["id"], member)] = (units, I.unit_dividend_cents(units, want))
    for k in set(expected) | set(paid):
        n_divs += 1
        if expected.get(k) != paid.get(k):
            problems.append(f"unit dividend {k}: paid {paid.get(k)}, holdings at kickoff give {expected.get(k)}")
    log(f"{season}: {len(idx)} indexes, {n_updates} index updates ({skipped} on days processed twice: dividends "
        f"only), {n_divs} unit dividends checked, {len(problems)} problem(s).")
    return problems, len(idx)


def watch(p):
    """Indexes whose unit value is outside the usual range (config/divisions.json watch_nav), as text lines. A flag
    for a person to look at, never a problem: nothing changes when an index drifts."""
    rows = p.select("athletes", index_group="not.is.null", select="season_id,ticker,name,fair_value",
                    order="season_id,ticker")
    return [f"{r['ticker']} ({r['name']}, {r['season_id']}) is ${r['fair_value']:,.2f}" for r in rows
            if I.out_of_range(r["fair_value"])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", choices=("test", "live"))
    ap.add_argument("--season", action="append")
    ap.add_argument("--watch", action="store_true", help="only list indexes outside the usual range (quick)")
    args = ap.parse_args()
    p = Project(args.target)
    flagged = watch(p)
    print("Index watch: " + ("; ".join(flagged) if flagged else
                             f"every index is inside the usual ${I.WATCH[0]:,}-${I.WATCH[1]:,} a unit."))
    if args.watch:
        sys.exit(0)
    seasons = args.season or sorted({a["season_id"] for a in p.select("athletes", index_group="not.is.null")})
    bad = []
    for s in seasons:
        bad += check_season(p, s)[0]
    for b in bad[:50]:
        print("  " + b)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
