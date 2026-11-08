"""The bigger NFL list for the sandbox: the 120 athletes listed today plus ESPN's preseason top 240 at QB/RB/WR/TE.

  python3 tools/seed_nfl.py              write data/listed_nfl_2026.csv and save/sandbox/nfl-2026.sqlite, then
                                         replay the season so far from the saved box scores (no downloads)
  --list-only                            write only the CSV (to look at in Excel)
  --through 2026-11-06                   replay up to this morning (default: as far as the Mac's save has gone)

Who is listed. The old rule (Milestone 1: top 120 by 2025 points per game, 6+ games) missed rookies and players
who had a bad or short 2025 but were expected to matter in 2026. The new list is everyone the old rule listed
(nobody already traded is dropped) plus the first 240 quarterbacks, running backs, receivers and tight ends in
ESPN's preseason PPR draft ranks (data/nfl_preseason_2026.csv, from tools/fetch_nfl_preseason.py). A top-300
board holds about 240 of these once kickers and defenses are taken out.

Prices. The 120 keep exactly what they have today (same ticker, prior, start price), and the season keeps its
dividend rate, so nothing already listed moves because others joined. An added athlete's expected points per game
starts from ESPN's week-1 projection in this game's scoring, made before the first kickoff. When ESPN had none (hurt
or suspended for week 1), it is the middle projection of the nearest players at his position in the preseason order.
ESPN projects a healthy game, so it is then scaled to the listed athletes' footing: in each group, their expected
points over their own ESPN projections (QB about 0.74, RB 0.80, WR/TE 0.76; see projection_scale).
That sets his start price by the usual fair-value rule. From then on he is priced like everyone else: his points
so far pull his value toward what he actually scores, and his group's weekly re-check applies to him.

The replay runs the robot's own code (engine/nightly.py) on the cached ESPN box scores, so the save is what the
season would look like had these athletes been listed from the start. Nothing here touches a database or the
Mac's real save (save/game.sqlite is only read). Upload to the SANDBOX only:
  python3 tools/upload_season.py live --save save/sandbox/nfl-2026.sqlite --refresh
"""
import argparse
import csv
import os
import sqlite3
import statistics
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from adapters import espn_nfl as feed  # noqa: E402
from engine import ledger as L, nightly as N, pricing  # noqa: E402

MAC_SAVE = os.path.join(ROOT, "save", "game.sqlite")
PRESEASON = os.path.join(ROOT, "data", "nfl_preseason_2026.csv")
LIST = os.path.join(ROOT, "data", "listed_nfl_2026.csv")
SAVE = os.path.join(ROOT, "save", "sandbox", "nfl-2026.sqlite")
TOP = 240          # skill-position players taken from ESPN's preseason order
NEIGHBOURS = 6     # for a missing projection: this many players either side at his position
COLUMNS = ("order", "id", "ticker", "name", "team", "pos", "group", "why", "espn_rank", "prior_ppg", "proj_wk1",
           "prior_ptg", "price")


def read_mac_save(path=MAC_SAVE):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        meta = {k: L.meta(conn, k) for k in ("season", "sport", "rate", "economy", "created_at")}
        athletes = [dict(r) for r in conn.execute("SELECT * FROM athletes ORDER BY start_price DESC, id")]
        through = conn.execute("SELECT MAX(day) FROM games WHERE processed_at IS NOT NULL").fetchone()[0]
    finally:
        conn.close()
    return meta, athletes, through


def last_season_ppg(econ):
    """2025 points per game in this game's scoring, for the added athletes' prior_ppg column (0 if he didn't play)."""
    w = econ["sports"]["NFL"]["scoring"]
    out = {}
    for r in pricing.load_csv(os.path.join(ROOT, "data", "nfl_2025.csv")):
        gp = float(r["gp"])
        if gp >= 1:
            out[r["id"]] = pricing.score(r, w) / gp
    return out


def filled_projections(pre):
    """proj_wk1 for every row; a blank is the median of the nearest projected players at the same position."""
    by_pos = {}
    for r in pre:
        by_pos.setdefault(r["pos"], []).append(r)
    out = {}
    for rows in by_pos.values():
        for i, r in enumerate(rows):
            if r["proj_wk1"]:
                out[r["id"]] = (float(r["proj_wk1"]), False)
                continue
            near = [float(x["proj_wk1"]) for x in rows[max(0, i - NEIGHBOURS): i + NEIGHBOURS + 1] if x["proj_wk1"]]
            out[r["id"]] = (statistics.median(near) if near else 0.0, True)
    return out


def projection_scale(old, pre_by_id):
    """Per group: the listed athletes' expected points per team game over their ESPN week-1 projections (sum over
    sum). ESPN projects a game he plays, at full health; the game's prior counts games he misses and how far last
    season's numbers fall back. Scaling by this puts an added athlete on the same footing as the listed ones."""
    num, den = {}, {}
    for a in old:
        p = pre_by_id.get(a["id"])
        if p and p["proj_wk1"]:
            num[a["grp"]] = num.get(a["grp"], 0.0) + a["prior_ptg"]
            den[a["grp"]] = den.get(a["grp"], 0.0) + float(p["proj_wk1"])
    return {g: num[g] / den[g] for g in num}


def listing(meta=None, old=None):
    """The listed athletes, old ones first (as they are today), then the added ones in preseason order."""
    if meta is None:
        meta, old, _ = read_mac_save()
    econ, rate = meta["economy"], meta["rate"]
    pre = pricing.load_csv(PRESEASON)
    pre_by_id = {r["id"]: r for r in pre}
    proj = filled_projections(pre)
    ppg25 = last_season_ppg(econ)
    old_ids = {a["id"] for a in old}
    rows = []
    for a in old:
        p = pre_by_id.get(a["id"], {})
        rows.append({"id": a["id"], "ticker": a["ticker"], "name": a["name"], "team": a["team"], "pos": a["pos"],
                     "group": a["grp"], "why": "listed already", "espn_rank": p.get("espn_rank", ""),
                     "prior_ppg": a["prior_ppg"], "proj_wk1": p.get("proj_wk1", ""),
                     "prior_ptg": a["prior_ptg"], "price": a["start_price"]})
    scale = projection_scale(old, pre_by_id)
    added = [r for r in pre[:TOP] if r["id"] not in old_ids]
    tickers = pricing.make_tickers(added, used={a["ticker"] for a in old})
    for r in added:
        ptg, guessed = proj[r["id"]]
        ptg *= scale[pricing.group_of("NFL", r["pos"])]
        price = max(0.01, pricing.fair_value(ptg, rate, econ, "NFL"))
        rows.append({"id": r["id"], "ticker": tickers[r["id"]], "name": r["name"], "team": r["team"], "pos": r["pos"],
                     "group": pricing.group_of("NFL", r["pos"]),
                     "why": "preseason top %d%s" % (TOP, ", projection from neighbours" if guessed else ""),
                     "espn_rank": r["espn_rank"], "prior_ppg": round(ppg25.get(r["id"], 0.0), 4),
                     "proj_wk1": r["proj_wk1"], "prior_ptg": round(ptg, 4), "price": round(price, 2)})
    order = {r["id"]: int(r["order"]) for r in pre}
    rows.sort(key=lambda r: (order.get(r["id"], 10 ** 6), r["id"]))
    for i, r in enumerate(rows, 1):
        r["order"] = i
    return rows


def write_list(rows, path=LIST):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def build_save(path, meta, rows):
    """A save like the Mac's at the season's start, holding the bigger list (and a placeholder player upload_season
    ignores)."""
    econ = meta["economy"]
    step = econ["market_maker"]["dollars_per_step"]
    conn = L.connect(path)
    conn.execute("BEGIN")
    for k, v in meta.items():
        L.set_meta(conn, k, v)
    for r in rows:
        conn.execute("INSERT INTO athletes VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (r["id"], r["ticker"], r["name"], r["team"], r["pos"], r["group"], r["prior_ppg"],
                      r["prior_ptg"], r["price"], step / r["price"], r["price"]))
    for g in pricing.sport_groups(econ, "NFL"):
        conn.execute("INSERT INTO groups VALUES (?, 1.0)", (g,))
    conn.execute("INSERT INTO players VALUES ('seed', 'Seed', ?, ?)",
                 (round(econ["starting_cash"] * 100), meta["created_at"]))
    conn.execute("COMMIT")
    return conn


def replay(conn, through_day):
    """Pay every saved game up to and including through_day, a day at a time, as the robot did."""
    N.sync_schedule(conn, feed, offline=True)
    days = [d for d in N.days_to_process(conn, N._next_day(through_day)) if d <= through_day]
    for day in days:
        now = datetime.fromisoformat(N._next_day(day) + "T09:00:00+00:00").astimezone(timezone.utc)
        N.process_day(conn, day, N.fetch_day(conn, day, feed, offline=True), now)
    return days


def keep_history(conn, mac=MAC_SAVE):
    """Payouts and games the Mac's save already has keep its times: when each game was processed, and for each
    payout when it was paid and the moment holdings were counted (games before 18 Oct were paid on the old midnight
    rule; the playtest server and the sandbox hold those times, and payouts there can't be changed). Added
    athletes' payouts are new rows, on today's rule: holdings counted at kickoff."""
    conn.execute("ATTACH ? AS mac", (f"file:{mac}?mode=ro",))
    conn.execute("BEGIN")
    conn.execute("""UPDATE games SET processed_at = (SELECT m.processed_at FROM mac.games m WHERE m.id = games.id)
                    WHERE id IN (SELECT id FROM mac.games WHERE processed_at IS NOT NULL)""")
    conn.execute("""UPDATE payouts SET
        record_time = (SELECT m.record_time FROM mac.payouts m WHERE m.game_id = payouts.game_id
                         AND m.athlete_id = payouts.athlete_id),
        paid_at = (SELECT m.paid_at FROM mac.payouts m WHERE m.game_id = payouts.game_id
                     AND m.athlete_id = payouts.athlete_id)
        WHERE EXISTS (SELECT 1 FROM mac.payouts m WHERE m.game_id = payouts.game_id
                        AND m.athlete_id = payouts.athlete_id)""")
    conn.execute("COMMIT")
    conn.execute("DETACH mac")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--through", help="last game day to replay (default: the Mac save's last paid day)")
    args = ap.parse_args()
    meta, old, mac_through = read_mac_save()
    rows = listing(meta, old)
    write_list(rows)
    added = [r for r in rows if r["why"] != "listed already"]
    print(f"{os.path.relpath(LIST, ROOT)}: {len(rows)} NFL athletes ({len(old)} listed already, {len(added)} added; "
          f"{sum('neighbours' in r['why'] for r in added)} priced from neighbours)")
    for pos in ("QB", "RB", "WR", "TE"):
        ps = [r["price"] for r in added if r["pos"] == pos]
        if ps:
            print(f"  added {pos}: {len(ps)}, start prices ${min(ps):.2f} to ${max(ps):.2f}, "
                  f"middle ${statistics.median(ps):.2f}")
    if args.list_only:
        return
    if os.path.exists(SAVE):
        sys.exit(f"{os.path.relpath(SAVE, ROOT)} already exists. Move it away first to build it again.")
    os.makedirs(os.path.dirname(SAVE), exist_ok=True)
    conn = build_save(SAVE, meta, rows)
    days = replay(conn, args.through or mac_through)
    keep_history(conn)
    print(f"{os.path.relpath(SAVE, ROOT)}: replayed {len(days)} game days, {days[0] if days else '-'} to "
          f"{days[-1] if days else '-'}. Sandbox only: python3 tools/upload_season.py live --save "
          f"{os.path.relpath(SAVE, ROOT)} --refresh")
    conn.close()


if __name__ == "__main__":
    main()
