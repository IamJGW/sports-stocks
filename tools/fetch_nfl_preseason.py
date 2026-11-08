"""Save ESPN's 2026 preseason fantasy list for the NFL: data/nfl_preseason_2026.csv (open it in Excel).

  python3 tools/fetch_nfl_preseason.py                 download ESPN's fantasy player list and write the CSV
  python3 tools/fetch_nfl_preseason.py --from FILE     write the CSV from a copy already downloaded

One row per quarterback, running back, receiver and tight end ESPN ranks, in ESPN's preseason PPR draft order
(kickers and defenses don't trade in this game, so they're left out). Columns:

  order      1 = the first QB/RB/WR/TE in ESPN's preseason PPR ranks, 2 = the next, ...
  espn_rank  ESPN's own rank, which counts kickers and defenses and skips players ESPN has since dropped
  id         ESPN's athlete id (the same id the box scores use)
  proj_wk1   ESPN's week-1 projection in this game's scoring (half a point a catch), made before the season's
             first kickoff: the preseason view of what he scores in a game. Blank when ESPN had no week-1 number
             (hurt or suspended for week 1).

Used by tools/seed_nfl.py to pick and price the athletes added to the NFL list. One request to ESPN's fantasy
service (the same free, unofficial kind of feed as the box scores; see PROJECT_PLAN.md on licensed data).
"""
import argparse
import csv
import gzip
import json
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "nfl_preseason_2026.csv")
URL = ("https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026/segments/0/leaguedefaults/3"
       "?view=kona_player_info")
FILTER = {"players": {"filterSlotIds": {"value": [0, 2, 4, 6]}, "limit": 600,
                      "sortDraftRanks": {"sortPriority": 1, "sortAsc": True, "value": "PPR"}}}
POS = {1: "QB", 2: "RB", 3: "WR", 4: "TE"}
RECEPTIONS = "53"   # ESPN's stat id for catches; its default scoring gives a point a catch, this game half
COLUMNS = ("order", "espn_rank", "id", "name", "pos", "team", "proj_wk1")


def download():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "X-Fantasy-Filter": json.dumps(FILTER)})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def team_names():
    """ESPN team id -> the abbreviation the box scores use, read from the saved 2026 schedules."""
    out, folder = {}, os.path.join(ROOT, "data", "espn_nfl_2026")
    for f in sorted(os.listdir(folder)):
        if f.startswith("schedule_"):
            for e in json.load(gzip.open(os.path.join(folder, f))).get("events", []):
                for c in e["competitions"][0]["competitors"]:
                    out[int(c["team"]["id"])] = c["team"]["abbreviation"]
    return out


def week1_half_ppr(player):
    for s in player.get("stats", []):
        if s.get("seasonId") == 2026 and s.get("scoringPeriodId") == 1 and s.get("statSourceId") == 1:
            if not s.get("appliedTotal"):
                return None
            return round(s["appliedTotal"] - 0.5 * s.get("stats", {}).get(RECEPTIONS, 0), 2)
    return None


def rows(data):
    teams = team_names()
    out = []
    for x in data["players"]:
        p = x["player"]
        rank = p.get("draftRanksByRankType", {}).get("PPR", {}).get("rank")
        if not rank or p.get("defaultPositionId") not in POS:
            continue
        out.append({"espn_rank": rank, "id": str(p["id"]), "name": p["fullName"], "pos": POS[p["defaultPositionId"]],
                    "team": teams.get(p.get("proTeamId"), "FA"), "proj_wk1": week1_half_ppr(p)})
    out.sort(key=lambda r: (r["espn_rank"], r["name"]))
    for i, r in enumerate(out, 1):
        r["order"] = i
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src")
    args = ap.parse_args()
    data = json.load(open(args.src)) if args.src else download()
    got = rows(data)
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in got:
            w.writerow({**r, "proj_wk1": "" if r["proj_wk1"] is None else r["proj_wk1"]})
    print(f"{os.path.relpath(OUT, ROOT)}: {len(got)} players ranked by ESPN, "
          f"{sum(1 for r in got if r['proj_wk1'] is None)} without a week-1 projection")


if __name__ == "__main__":
    main()
