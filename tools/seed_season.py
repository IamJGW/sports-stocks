"""List a sport's athletes for the 2026-27 season and build the save its online season is uploaded from.

  python3 tools/seed_season.py nba            write data/listed_nba_2027.csv and save/nba-2027.sqlite
  python3 tools/seed_season.py nhl            the same for the NHL
  --list-only                                  write only the CSV (to look at in Excel)

The listing is the economy workbook's rule, one season on (as Milestone 1 did for the NFL): the top 150 by fantasy
points per game in 2025-26 (data/nba_2026.csv, data/nhl_2026.csv; ESPN names a season by the year it ends), with at
least 25 games, priced from the workbook's levers in config/economy.json. Tickers never repeat across the three
sports (NBA avoids the NFL's; NHL avoids both), so a league trading all three shows each ticker once.

Nothing here touches the internet or a database. Putting the season online is a separate step (1 December, test
project first):  python3 tools/upload_season.py test --save save/nba-2027.sqlite
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from engine import ledger as L, pricing  # noqa: E402

SEASON = 2027          # the online season id's year: nba-2027, nhl-2027
PRIOR = 2026           # last season's totals: ESPN's 2026 = 2025-26
CREATED = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)   # fixed, so the save is the same every time it's built
COLUMNS = ("rank", "id", "ticker", "name", "team", "pos", "group", "gp", "ppg", "prior_ptg", "price")


def econ():
    with open(os.path.join(ROOT, "config", "economy.json")) as f:
        return json.load(f)


def nfl_tickers():
    """The NFL season's tickers: from the Mac's NFL save when there is one (what was uploaded), else worked out the
    same way new_game.py did from data/nfl_2025.csv. Plus the bigger NFL list's (data/listed_nfl_2026.csv, from
    tools/seed_nfl.py), so the sandbox's added NFL athletes never share a ticker with the NBA or NHL either."""
    bigger = os.path.join(ROOT, "data", "listed_nfl_2026.csv")
    extra = {r["ticker"] for r in pricing.load_csv(bigger)} if os.path.exists(bigger) else set()
    return extra | _nfl_save_tickers()


def _nfl_save_tickers():
    save = os.path.join(ROOT, "save", "game.sqlite")
    if os.path.exists(save):
        conn = sqlite3.connect(f"file:{save}?mode=ro", uri=True)
        try:
            return {t for (t,) in conn.execute("SELECT ticker FROM athletes")}
        finally:
            conn.close()
    book = pricing.starting_book(pricing.load_csv(os.path.join(ROOT, "data", "nfl_2025.csv")), econ(), "NFL")
    return set(pricing.make_tickers(book["athletes"]).values())


def taken_tickers(sport):
    """Tickers the sport must not reuse: the NFL's, and for the NHL the NBA's too (the NBA is listed first)."""
    used = nfl_tickers()
    if sport == "NHL":
        used |= {r["ticker"] for r in listing("NBA", used=set(used))[0]}
    return used


def prior_rows(sport):
    return pricing.load_csv(os.path.join(ROOT, "data", f"{sport.lower()}_{PRIOR}.csv"))


def listing(sport, used=None):
    """The listed athletes in rank order, each with its ticker, and the sport's dividend rate."""
    e = econ()
    book = pricing.starting_book(prior_rows(sport), e, sport)
    tickers = pricing.make_tickers(book["athletes"], used=taken_tickers(sport) if used is None else used)
    rows = [{"rank": a["rank"], "id": a["id"], "ticker": tickers[a["id"]], "name": a["name"], "team": a["team"],
             "pos": a["pos"], "group": a["group"], "gp": int(a["gp"]), "ppg": round(a["ppg"], 4),
             "prior_ptg": round(a["prior_ptg"], 4), "price": round(a["price"], 2)} for a in book["athletes"]]
    return rows, book["rate"]


def write_list(sport, rows):
    path = os.path.join(ROOT, "data", f"listed_{sport.lower()}_{SEASON}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def build_save(sport, path, used=None):
    """A save holding the season's athletes, groups and levers (and a placeholder player upload_season ignores)."""
    conn = L.connect(path)
    L.create_game(conn, econ(), prior_rows(sport), sport, SEASON, "seed", "Seed", CREATED,
                  used_tickers=taken_tickers(sport) if used is None else used)
    return conn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sport", choices=["nba", "nhl"])
    ap.add_argument("--list-only", action="store_true")
    args = ap.parse_args()
    sport = args.sport.upper()
    rows, rate = listing(sport)
    path = write_list(sport, rows)
    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r["price"])
    print(f"{os.path.relpath(path, ROOT)}: {len(rows)} {sport} athletes, dividend rate ${rate:.5f} per point per share")
    for g, prices in sorted(groups.items()):
        print(f"  {g}: {len(prices)} athletes, average start price ${sum(prices) / len(prices):.2f}")
    if args.list_only:
        return
    save = os.path.join(ROOT, "save", f"{args.sport}-{SEASON}.sqlite")
    if os.path.exists(save):
        sys.exit(f"{os.path.relpath(save, ROOT)} already exists. Move it away first to build it again.")
    os.makedirs(os.path.dirname(save), exist_ok=True)
    build_save(sport, save).close()
    print(f"{os.path.relpath(save, ROOT)} built. On 1 December (test project first): "
          f"python3 tools/upload_season.py test --save {os.path.relpath(save, ROOT)}")


if __name__ == "__main__":
    main()
