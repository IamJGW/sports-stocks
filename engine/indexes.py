"""Index units (INDEXES.md, 27 Nov design): the arithmetic of one overnight update, and the rows the online robot
sends for it (db/migrations/012_index_units.sql checks them before keeping them).

An index is held as units. A unit holds `weights[a]` shares of each member a. At an update:
  - NAV after = sum over the current weights of (shares per unit x member's new fair value); no members: unchanged.
  - Each game's dividend per unit = sum over the current weights of (shares per unit x his per-share payout).
  - New weights: equal weight on the new members (the season's athletes now on the group's teams),
    NAV after / (n x his new fair value) each. The reset never moves NAV.
research/index_fund_sim.py runs the same rules on the Mac's save; tests/test_index_units.py checks they agree.
"""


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
    members = sorted(members)
    n = len(members)
    return nav, divs, {a: nav / (n * fair_after[a]) for a in members}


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
                      "dividend_per_unit": sum(divs.values()), "members": len(w)})
    return rows, state, lines
