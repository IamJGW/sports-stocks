"""Index units (INDEXES.md, 27 Nov design): the arithmetic of one overnight update, and the rows the online robot
sends for it (db/migrations/012_index_units.sql checks them before keeping them).

An index is held as units. A unit holds `weights[a]` shares of each member a. At an update:
  - NAV after = sum over the current weights of (shares per unit x member's new fair value); no members: unchanged.
  - Each game's dividend per unit = sum over the current weights of (shares per unit x his per-share payout).
  - New weights on the new members (the season's athletes now on the group's teams): each member's share of the
    unit's value follows his fair value, and no member is more than MAX_WEIGHT of it (Justin, 1 Dec 2026, "the middle
    option ... similar to QQQ"; it replaced equal weight before anyone held a unit). The reset never moves NAV.
research/index_fund_sim.py runs the same rules on the Mac's save; tests/test_index_units.py checks they agree.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CONF = json.load(open(os.path.join(ROOT, "config", "divisions.json")))
MAX_WEIGHT = _CONF["max_weight"]            # 0.25: no athlete above a quarter of a unit
WATCH = tuple(_CONF["watch_nav"])           # (25, 400): a NAV outside this is flagged, not changed


def shares(fair, members, cap=MAX_WEIGHT):
    """Each member's share of a unit's value: in proportion to fair value, with none above cap. A capped member's
    excess goes to the rest in proportion to their fair values, again and again until nobody is over. With too few
    members to respect the cap (fewer than 1 / cap), every member gets the same share."""
    members = sorted(members)
    n = len(members)
    if not n:
        return {}
    cap = max(cap, 1.0 / n)
    capped, share = set(), {}
    while True:
        free = [a for a in members if a not in capped]
        if not free:
            return {a: 1.0 / n for a in members}
        room = 1.0 - cap * len(capped)
        total = sum(fair[a] for a in free)
        share = {a: room * fair[a] / total for a in free}
        over = [a for a in free if share[a] > cap * (1 + 1e-12)]
        if not over:
            break
        capped.update(over)
    share.update({a: cap for a in capped})
    return share


def out_of_range(nav, watch=WATCH):
    """True when a NAV has drifted outside the usual range (flag it; nothing changes)."""
    return not watch[0] <= nav <= watch[1]


def step(weights, nav, fair_after, pays, members):
    """One update. weights {athlete: shares per unit} (the current ones), nav (current NAV), fair_after {athlete: new
    fair value} (members old and new), pays {game: {athlete: per-share payout}}, members: the new members.
    Returns (new NAV, {game: dividend per unit > 0}, new weights)."""
    if weights:
        nav = sum(weights[a] * fair_after[a] for a in sorted(weights))
    divs = {}
    for g in sorted(pays):
        per = sum(weights[a] * p for a, p in sorted(pays[g].items()) if a in weights)
        if per > 0:
            divs[g] = per
    return nav, divs, {a: nav * x / fair_after[a] for a, x in shares(fair_after, members).items()}


def unit_dividend_cents(units, per_unit):
    """One holder's unit dividend for one game, rounded once to the nearest cent (half a cent up), as athletes'."""
    return int(round(units * per_unit * 100, 6) + 0.5)


def from_season(d):
    """The robot_season reply's 'indexes' as [{id, ticker, name, teams, nav, weights {espn id: spu}}]; None when the
    database has no index units (before migration 012)."""
    if "indexes" not in d:
        return None
    return [{"id": x["id"], "ticker": x["ticker"], "name": x["name"], "teams": set(x["teams"]), "nav": float(x["nav"]),
             "weights": {a: float(w) for a, w in (x["weights"] or {}).items()}} for x in d["indexes"]]


def day_rows(indexes, conn, season, game_ids, holders, kick):
    """After the in-memory save has processed a day: every index's update, as rows to add to robot_day's.
    game_ids: the day's games (ESPN ids); holders {(record time, athlete id): [holder rows]} and kick {game id:
    record time} as engine/robot.py reads them from robot_game_holders. Returns (rows, new state, report lines)."""
    pre = season + ":"
    fair = {r["id"]: r["fair_value"] for r in conn.execute("SELECT id, fair_value FROM athletes")}
    team = {r["id"]: r["team"] for r in conn.execute("SELECT id, team FROM athletes")}
    marks = ",".join("?" * len(game_ids))
    pays = {}
    for r in conn.execute(f"SELECT game_id, athlete_id, per_share FROM payouts WHERE game_id IN ({marks})", game_ids):
        pays.setdefault(r["game_id"], {})[r["athlete_id"]] = r["per_share"]
    rows = {"payouts": [], "dividends": [], "athletes": [], "fair_values": [], "index_weights": []}
    state, lines = [], []
    for x in indexes:
        members = [a for a, t in team.items() if t in x["teams"]]
        nav, divs, w = step(x["weights"], x["nav"], fair, pays, members)
        rows["athletes"].append({"id": x["id"], "team": "INDEX", "fair_value": nav})
        rows["fair_values"].append({"athlete_id": x["id"], "fair_value": nav})
        rows["index_weights"] += [{"index_id": x["id"], "athlete_id": pre + a, "shares_per_unit": s}
                                  for a, s in sorted(w.items())]
        for g, per in sorted(divs.items()):
            rows["payouts"].append({"game_id": pre + g, "athlete_id": x["id"], "points": 0.0, "boost": 1.0,
                                    "per_share": per})
            for h in holders.get((kick[pre + g], x["id"]), []):
                rows["dividends"].append({"market_id": h["market_id"], "game_id": pre + g, "athlete_id": x["id"],
                                          "member_id": h["member_id"], "shares": h["shares"],
                                          "cents": unit_dividend_cents(h["shares"], per)})
        state.append({**x, "nav": nav, "weights": w})
        lines.append({"ticker": x["ticker"], "name": x["name"], "nav_before": x["nav"], "nav": nav,
                      "dividend_per_unit": sum(divs.values()), "members": len(w),
                      "outside_usual_range": out_of_range(nav)})
    return rows, state, lines
