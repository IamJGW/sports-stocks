"""Index units (INDEXES.md, 27 Nov 2026 design): can they be farmed? Read-only; writes nothing but its report.

Replays the solo NFL save (save/game.sqlite, opened read-only) one overnight update at a time and runs each index as a
held unit under the proposed rules:

  - A unit's value (its NAV) = the sum over members of (member shares per unit x member fair value). Fair value only.
  - Equal weight: at every overnight update, after fair values are set, each member's shares per unit are reset so
    every member is the same share of the NAV. The NAV doesn't change at that moment (like a divisor change).
  - Members for a day are fixed by the morning update: an athlete's team as the last update left it.
  - Dividends pass through: for each member's game, a unit pays (his shares per unit) x (his per-share payout) to
    whoever held the unit at that game's kickoff.
  - The market maker sells and buys units exactly as an athlete: price = NAV x q^held x (1 +/- spread/2), with the
    index's own holdings count and its own step (dollars per 1% step x members at the start, so $X of units leans as
    much as $X spread over the members would). Members' prices never see unit trades.
  - Closed: the market maker is out of a unit from the first kickoff of any member's game until the overnight update
    processes it (rule "member"), or from the first kickoff of any game in the sport (rule "sport").

Each strategy runs in its own league with the market maker starting at zero holdings, and reports money made against
"fair": what the same holdings would have earned at fair value with no trading costs (fair-value changes plus
dividends). A strategy that beats fair, other than by rounding, is a farm.

Run from sports-exchange/:  python3 research/index_fund_sim.py  [--spreads 0.04,0.02,0.01] [--save ...] [--out FILE]
The 27 Nov 2026 run is saved in research/INDEX_FUND_SIM_RESULTS.md (the save grows nightly, so later runs differ).
"""
import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from engine import indexes as IX, market_maker as MM  # noqa: E402
from tools import index_groups as IG  # noqa: E402

UPDATE_HOUR_UTC = 9          # the overnight update runs about 4-5am Eastern
UNIT_START = 100.0           # a unit starts at $100, so its price is the index level in dollars


def utc(text):
    return dt.datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")


# ---- The season, as the save has it

class Season:
    def __init__(self, path):
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        meta = {r["key"]: r["value"] for r in c.execute("SELECT * FROM meta")}
        self.econ = json.loads(meta["economy"])
        self.sport = json.loads(meta["sport"])
        self.ath = {r["id"]: dict(r) for r in c.execute("SELECT * FROM athletes")}
        self.days = [r[0] for r in c.execute("SELECT DISTINCT day FROM fair_values ORDER BY day")]
        self.fv = defaultdict(dict)                   # day -> athlete -> fair value set by that day's update
        for r in c.execute("SELECT * FROM fair_values"):
            self.fv[r["day"]][r["athlete_id"]] = r["fair_value"]
        self.games = defaultdict(list)                # day -> [game]
        for r in c.execute("SELECT * FROM games WHERE processed_at IS NOT NULL ORDER BY kickoff"):
            self.games[r["day"]].append(dict(r, kick=utc(r["kickoff"])))
        self.pay = defaultdict(dict)                  # game -> athlete -> per share
        self.line_team = {}                           # (game, athlete) -> team he played for
        for r in c.execute("SELECT * FROM payouts"):
            self.pay[r["game_id"]][r["athlete_id"]] = r["per_share"]
        for r in c.execute("SELECT game_id, athlete_id, team FROM stat_lines"):
            self.line_team[(r["game_id"], r["athlete_id"])] = r["team"]
        self.through = self.days[-1]
        # Teams: as each update leaves them (athletes.team is set from the stat line), and before the first one,
        # the team of each athlete's first stat line (else his listed team).
        first = {}
        for d in self.days:
            for g in self.games[d]:
                for a in self.pay[g["id"]]:
                    first.setdefault(a, self.line_team.get((g["id"], a), self.ath[a]["team"]))
        team = {a: first.get(a, x["team"]) for a, x in self.ath.items()}
        self.team_before = []                         # k -> {athlete: team} during day k (before update k)
        self.fv_before = []                           # k -> {athlete: fair value} during day k
        fv = {a: x["start_price"] for a, x in self.ath.items()}
        for d in self.days:
            self.team_before.append(dict(team))
            self.fv_before.append(dict(fv))
            for g in self.games[d]:
                for a in self.pay[g["id"]]:
                    team[a] = self.line_team.get((g["id"], a), team[a])
            fv.update(self.fv[d])
        self.team_after_last, self.fv_after_last = team, fv

    def update_time(self, k):
        d = dt.date.fromisoformat(self.days[k]) + dt.timedelta(days=1)
        return dt.datetime(d.year, d.month, d.day, UPDATE_HOUR_UTC)


# ---- One index as a held unit

WEIGHTING = "capped"


def reweigh(nav, fair, mem, weighting):
    """Shares per unit at an update: equal weight, or capped fair-value weight (engine/indexes.shares)."""
    if weighting == "equal":
        return {a: nav / (len(mem) * fair[a]) for a in mem}
    return {a: nav * x / fair[a] for a, x in IX.shares(fair, mem).items()}


class Fund:
    """Shares per unit, NAV and per-unit dividends at every update, for one group."""

    def __init__(self, s, group_id, teams, weighting=None):
        """weighting: 'capped' (as built since 1 Dec: shares follow fair value, none above engine.indexes.MAX_WEIGHT)
        or 'equal' (the 27 Nov design). Listing is always equal, as robot_list_indexes does."""
        weighting = weighting or WEIGHTING
        self.id, self.teams = group_id, set(teams)
        self.nav = [UNIT_START]                       # nav[k] = NAV during day k (before update k); nav[K] = now
        self.w = []                                   # w[k] = {athlete: shares per unit} during day k
        self.members = []
        self.div = []                                 # div[k] = [(kickoff, per unit $, game)] for day k's games
        self.closes = []                              # closes[k] = first kickoff of a member's game on day k
        self.rebalance_gap = 0.0                      # largest |NAV after reset - NAV before reset|
        self.changes = []                             # (k, joined, left)
        nav = UNIT_START
        for k, d in enumerate(s.days):
            mem = sorted(a for a, t in s.team_before[k].items() if t in self.teams)
            fvb = s.fv_before[k]
            if k == 0:
                w = {a: nav / (len(mem) * fvb[a]) for a in mem}
            else:
                prev = set(self.members[-1])
                if set(mem) != prev:
                    self.changes.append((k, sorted(set(mem) - prev), sorted(prev - set(mem))))
                w = reweigh(nav, fvb, mem, weighting) if mem else {}
                self.rebalance_gap = max(self.rebalance_gap, abs(sum(w[a] * fvb[a] for a in mem) - nav))
            self.w.append(w)
            self.members.append(mem)
            divs, first = [], None
            for g in s.games[d]:
                if any(s.team_before[k].get(a) in (g["home"], g["away"]) for a in mem):
                    first = g["kick"] if first is None else min(first, g["kick"])
                per = sum(w[a] * p for a, p in s.pay[g["id"]].items() if a in w)
                if per:
                    divs.append((g["kick"], per, g["id"]))
            self.div.append(divs)
            self.closes.append(first)
            fva = dict(fvb, **s.fv[d])
            nav = sum(w[a] * fva[a] for a in mem) if mem else nav
            self.nav.append(nav)
        self.step_shares = s.econ["market_maker"]["dollars_per_step"] * max(1, len(self.members[0])) / UNIT_START


# ---- A league with one market maker and players (money in cents)

class League:
    def __init__(self, s, fund, mm, start_cents=10_000_000):
        self.s, self.f, self.mm = s, fund, mm
        self.held = defaultdict(int)                  # security -> shares players hold (the market maker's count)
        self.cash = defaultdict(lambda: start_cents)
        self.start = start_cents
        self.pos = defaultdict(lambda: defaultdict(int))
        self.fair = defaultdict(float)                # player -> fair-value return on his holdings, $ (no costs)
        self.spent_spread = defaultdict(int)

    def price(self, sec, k):
        """(fair value, step shares) of a security during day k."""
        if sec == "UNIT":
            return self.f.nav[k], self.f.step_shares
        fv = self.s.fv_before[k] if k < len(self.s.days) else self.s.fv_after_last
        return fv[sec], self.s.ath[sec]["step_shares"]

    def buy(self, p, sec, n, k):
        fv, st = self.price(sec, k)
        c = MM.buy_cost_cents(fv, self.held[sec], n, st, self.mm)
        self.cash[p] -= c
        self.held[sec] += n
        self.pos[p][sec] += n
        return c

    def sell(self, p, sec, n, k):
        n = min(n, self.pos[p][sec])
        fv, st = self.price(sec, k)
        c = MM.sell_proceeds_cents(fv, self.held[sec], n, st, self.mm)
        self.cash[p] += c
        self.held[sec] -= n
        self.pos[p][sec] -= n
        return c

    def units_for(self, cents, sec, k):
        fv, st = self.price(sec, k)
        return MM.most_affordable(fv, self.held[sec], cents, st, self.mm)

    def overnight(self, k):
        """Update k: pay day k's dividends to holders (all held since the morning: the strategies trade only in the
        open window before the first kickoff), then fair values move. Fair return is booked for every holding."""
        d = self.s.days[k]
        for p, h in self.pos.items():
            for sec, n in h.items():
                if not n:
                    continue
                if sec == "UNIT":
                    for _, per, _ in self.f.div[k]:
                        self.cash[p] += int(round(n * per * 100, 6) + 0.5)
                        self.fair[p] += n * per
                    self.fair[p] += n * (self.f.nav[k + 1] - self.f.nav[k])
                else:
                    for g in self.s.games[d]:
                        per = self.s.pay[g["id"]].get(sec)
                        if per:
                            self.cash[p] += int(round(n * per * 100, 6) + 0.5)
                            self.fair[p] += n * per
                    after = self.s.fv[d].get(sec, self.s.fv_before[k][sec])
                    self.fair[p] += n * (after - self.s.fv_before[k][sec])

    def worth(self, p, k):
        """Cash + holdings at fair value during day k, cents."""
        return self.cash[p] + sum(n * self.price(sec, k)[0] * 100 for sec, n in self.pos[p].items())

    def result(self, p, k):
        made = (self.worth(p, k) - self.start) / 100
        return made, self.fair[p], made - self.fair[p]


# ---- Strategies. Each returns (made $, fair $, made - fair $) per player, or a dict of them.

def hold(s, f, mm, cents=1_000_000):
    L = League(s, f, mm)
    L.buy("A", "UNIT", L.units_for(cents, "UNIT", 0), 0)
    for k in range(len(s.days)):
        L.overnight(k)
    K = len(s.days)
    return L.result("A", K)


def round_trips(s, f, mm, loops=100, cents=1_000_000):
    L = League(s, f, mm)
    for _ in range(loops):
        n = L.units_for(cents, "UNIT", 0)
        L.buy("A", "UNIT", n, 0)
        L.sell("A", "UNIT", n, 0)
    return L.result("A", 0)


def capture(s, f, mm, cents=1_000_000):
    """Buy before every update that pays the unit a dividend, sell straight after it."""
    L = League(s, f, mm)
    for k in range(len(s.days)):
        if f.div[k]:
            L.buy("A", "UNIT", L.units_for(cents, "UNIT", k), k)
            L.overnight(k)
            L.sell("A", "UNIT", L.pos["A"]["UNIT"], k + 1)
    return L.result("A", len(s.days))


def basket_switch(s, f, mm, cents=1_000_000):
    """Hold the members as a basket, switch to units at every open window, switch back at the next."""
    L = League(s, f, mm)
    mem = f.members[0]
    for a in mem:
        L.buy("A", a, L.units_for(cents // len(mem), a, 0), 0)
    for k in range(len(s.days)):
        if k % 2 == 0:
            got = sum(L.sell("A", a, L.pos["A"][a], k) for a in list(L.pos["A"]) if a != "UNIT")
            L.buy("A", "UNIT", L.units_for(got, "UNIT", k), k)
        else:
            got = L.sell("A", "UNIT", L.pos["A"]["UNIT"], k)
            mem = [a for a in f.members[k] if s.fv_before[k][a] * 100 < got // max(1, len(f.members[k]))]
            for a in mem:
                L.buy("A", a, L.units_for(got // len(mem), a, k), k)
        L.overnight(k)
    return L.result("A", len(s.days))


def pump_members_sell_unit(s, f, mm, pump=5_000_000, cents=1_000_000):
    """Hold units; buy $pump of each member (pushing member prices up); sell the units; sell the members back."""
    L = League(s, f, mm, start_cents=10_000_000 + pump * 40)
    L.buy("A", "UNIT", L.units_for(cents, "UNIT", 0), 0)
    for a in f.members[0]:
        L.buy("A", a, L.units_for(pump, a, 0), 0)
    L.sell("A", "UNIT", L.pos["A"]["UNIT"], 0)
    for a in f.members[0]:
        L.sell("A", a, L.pos["A"][a], 0)
    return L.result("A", 0)


def pump_unit_sell_members(s, f, mm, pump=20_000_000, cents=1_000_000):
    """Hold the basket; buy $pump of units (pushing the unit price up); sell the basket; sell the units back."""
    L = League(s, f, mm, start_cents=10_000_000 + pump)
    for a in f.members[0]:
        L.buy("A", a, L.units_for(cents // len(f.members[0]), a, 0), 0)
    L.buy("A", "UNIT", L.units_for(pump, "UNIT", 0), 0)
    for a in f.members[0]:
        L.sell("A", a, L.pos["A"][a], 0)
    L.sell("A", "UNIT", L.pos["A"]["UNIT"], 0)
    return L.result("A", 0)


def cooperate(s, f, mm, cents=1_000_000, pump=20_000_000):
    """A buys units; B buys a pile (the unit's price leans up); A sells into it; B sells back."""
    L = League(s, f, mm, start_cents=10_000_000 + pump)
    L.buy("A", "UNIT", L.units_for(cents, "UNIT", 0), 0)
    L.buy("B", "UNIT", L.units_for(pump, "UNIT", 0), 0)
    L.sell("A", "UNIT", L.pos["A"]["UNIT"], 0)
    L.sell("B", "UNIT", L.pos["B"]["UNIT"], 0)
    a, b = L.result("A", 0), L.result("B", 0)
    return tuple(x + y for x, y in zip(a, b))


def stale(s, f, mm, cents=1_000_000, open_in_games=False):
    """Knows each update's result once the games are over. If the unit traded between the last final whistle and
    the update (open_in_games), buy at the stale price when the coming update will rise more than the spread, sell
    after. Under either closing rule that window doesn't exist: the earliest buy is after the update."""
    L = League(s, f, mm)
    trades = 0
    for k in range(len(s.days) - 1):
        if not open_in_games or f.closes[k] is None:
            continue
        n = L.units_for(cents, "UNIT", k)
        if MM.sell_proceeds_cents(f.nav[k + 1], n, n, f.step_shares, mm) > MM.buy_cost_cents(
                f.nav[k], 0, n, f.step_shares, mm):
            L.buy("A", "UNIT", n, k)      # at day k's (stale) NAV, after kickoff: no dividend for day k
            L.sell("A", "UNIT", n, k + 1)
            trades += 1
    made, fair, edge = L.result("A", len(s.days) - 1)
    return made, fair, edge, trades


def idle_updates(s, f, sport_rule):
    """Updates where the unit was open right up to the update (no member played that day) yet its NAV moved: the
    group re-check. Returns [(day, NAV change)]."""
    out = []
    for k, d in enumerate(s.days):
        open_through = f.closes[k] is None and not (sport_rule and s.games[d])
        if open_through and abs(f.nav[k + 1] / f.nav[k] - 1) > 1e-12:
            out.append((d, f.nav[k + 1] / f.nav[k] - 1))
    return out


def idle_oracle(s, f, mm, sport_rule, cents=1_000_000):
    """Knows how the group re-check will move fair values at an update the unit stays open up to (none of its
    members played that day, so the closing rule never shut it). Buys before when the move beats the spread, sells
    after. A real player can only estimate the re-check from the week's box scores; this is the most he could make."""
    L = League(s, f, mm)
    for d, _ in idle_updates(s, f, sport_rule):
        k = s.days.index(d)
        n = L.units_for(cents, "UNIT", k)
        if MM.sell_proceeds_cents(f.nav[k + 1], n, n, f.step_shares, mm) > MM.buy_cost_cents(
                f.nav[k], 0, n, f.step_shares, mm):
            L.buy("A", "UNIT", n, k)
            L.overnight(k)
            L.sell("A", "UNIT", n, k + 1)
    return L.result("A", len(s.days))


def rebalance_days(s, f, mm, cents=1_000_000):
    """Buy the morning before each update that changes members, sell straight after."""
    L = League(s, f, mm)
    days = [k - 1 for k, _, _ in f.changes if k >= 1]
    for k in days:
        L.buy("A", "UNIT", L.units_for(cents, "UNIT", k), k)
        L.overnight(k)
        L.sell("A", "UNIT", L.pos["A"]["UNIT"], k + 1)
    return L.result("A", len(s.days) - 1), len(days)


def inactive_news(s, f, sp):
    """News before kickoff: a member who won't play (no stat line in his team's game) loses fair value at the update,
    since the team game counts against him. Someone who knows sells the unit before kickoff and buys back after.
    Returns (times the known drag beat the spread, $ saved net of the spread on $10,000 each time)."""
    n, saved = 0, 0.0
    for k, d in enumerate(s.days):
        w, nav = f.w[k], f.nav[k]
        drag = 0.0
        for g in s.games[d]:
            for a in w:
                if s.team_before[k].get(a) in (g["home"], g["away"]) and a not in s.pay[g["id"]]:
                    drag += w[a] * (s.fv[d].get(a, s.fv_before[k][a]) - s.fv_before[k][a]) / nav
        if -drag > sp:
            n += 1
            saved += 10_000 * (-drag - sp)
    return n, saved


def inactive_news_athletes(s, sp):
    n, saved = 0, 0.0
    for k, d in enumerate(s.days):
        for g in s.games[d]:
            for a, x in s.ath.items():
                if s.team_before[k].get(a) in (g["home"], g["away"]) and a not in s.pay[g["id"]]:
                    drop = 1 - s.fv[d].get(a, s.fv_before[k][a]) / s.fv_before[k][a]
                    if drop > sp:
                        n += 1
                        saved += 10_000 * (drop - sp)
    return n, saved


# ---- Checks of the fund's own arithmetic

def check_fund(s, f):
    """Total return identity, and the NAV against 009's price-only level when membership never changed."""
    worst = 0.0
    for k, d in enumerate(s.days):
        mem = f.members[k]
        if not mem:
            continue
        fva = dict(s.fv_before[k], **s.fv[d])
        divs = sum(per for _, per, _ in f.div[k])
        pay = defaultdict(float)
        for g in s.games[d]:
            for a, p in s.pay[g["id"]].items():
                pay[a] += p
        expect = sum(f.w[k][a] * (fva[a] + pay[a]) for a in mem)   # the unit's holdings' total return
        worst = max(worst, abs(f.nav[k + 1] + divs - expect))
    ref = None
    if not f.changes and WEIGHTING == "equal":
        start = {a: s.fv_before[0][a] for a in f.members[0]}
        days = []
        for k, d in enumerate(s.days):
            pay = defaultdict(float)
            for g in s.games[d]:
                for a, p in s.pay[g["id"]].items():
                    pay[a] += p
            fva = dict(s.fv_before[k], **s.fv[d])
            days.append({a: (fva[a], pay[a]) for a in f.members[k]})
        ref = max(abs(p - f.nav[k + 1]) for k, (_, p) in enumerate(IG.level(start, days)))
    return worst, ref


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", default=os.path.join(ROOT, "save", "game.sqlite"))
    ap.add_argument("--spreads", default="0.04,0.02,0.01")
    ap.add_argument("--out")
    ap.add_argument("--weighting", choices=("capped", "equal"), default="capped")
    args = ap.parse_args()
    global WEIGHTING
    WEIGHTING = args.weighting
    s = Season(args.save)
    groups = [g for g in IG.groups() if g[1] == s.sport]
    funds = []
    for gid, _, kind, code, name, teams, _ in groups:
        n0 = sum(1 for t in s.team_before[0].values() if t in set(teams))
        if n0 == 0 or (kind == "team" and n0 < IG.load()["min_team_members"]):
            continue
        funds.append(Fund(s, gid, teams))
    out = [f"# Index unit simulation: {s.sport}, {len(s.days)} overnight updates from {s.days[0]} to {s.through}",
           f"{len(funds)} indexes (teams with at least 4 listed athletes, divisions, conferences). $10,000 per bet "
           "unless named. 'Beat fair' is money made minus what the same holdings earned at fair value with no "
           "trading costs; above zero (beyond a few cents of rounding) would be a farm.", ""]

    worst_id, worst_ref, gap = 0.0, 0.0, 0.0
    for f in funds:
        a, b = check_fund(s, f)
        worst_id = max(worst_id, a)
        worst_ref = max(worst_ref, b or 0.0)
        gap = max(gap, f.rebalance_gap)
    changes = [(f.id, s.days[k], j, l) for f in funds for k, j, l in f.changes]
    out += ["## The fund's own arithmetic",
            f"- NAV after each update + that day's per-unit dividends = what the unit's holdings were worth with that day's fair "
            f"values and dividends: largest gap ${worst_id:.2e} per unit.",
            f"- NAV against migration 009's price-only level (indexes whose members never changed): largest gap "
            f"${worst_ref:.2e}.",
            f"- Resetting the weights at an update moves the NAV by at most ${gap:.2e} per unit (it never should).",
            f"- Member changes in this data: {len(changes)} index-days "
            f"({', '.join(sorted({c[0] for c in changes}))}).", ""]

    for sp in [float(x) for x in args.spreads.split(",")]:
        mm = dict(s.econ["market_maker"], spread=sp)
        rows = defaultdict(list)
        for f in funds:
            rows["Hold all season"].append(hold(s, f, mm))
            rows["Buy then sell, 100 times"].append(round_trips(s, f, mm))
            rows["Buy before each dividend day, sell after"].append(capture(s, f, mm))
            rows["Basket to unit and back, every day"].append(basket_switch(s, f, mm))
            rows["Pump members $50k each, sell units"].append(pump_members_sell_unit(s, f, mm))
            rows["Pump units $200k, sell basket"].append(pump_unit_sell_members(s, f, mm))
            rows["Two players: B pumps units, A sells into it (A+B)"].append(cooperate(s, f, mm))
            r, n = rebalance_days(s, f, mm)
            rows["Buy before member-change updates, sell after"].append(r if n else (0.0, 0.0, 0.0))
            st = stale(s, f, mm)
            rows["Stale price: buy after the final whistle (as built: closed)"].append(st[:3])
            st2 = stale(s, f, mm, open_in_games=True)
            rows["Stale price IF the unit stayed open during games"].append(st2[:3])
            rows["Knows the re-check, closed only for members' games"].append(idle_oracle(s, f, mm, False))
            rows["Knows the re-check, closed for any game in the sport"].append(idle_oracle(s, f, mm, True))
        out += [f"## Spread {sp:.0%}", "",
                "| Strategy (summed over all indexes) | Made | Fair | Beat fair | Best single index beat fair |",
                "|---|---:|---:|---:|---:|"]
        for name, rs in rows.items():
            made, fair, edge = (sum(r[i] for r in rs) for i in range(3))
            best = max(r[2] for r in rs)
            out.append(f"| {name} | ${made:,.2f} | ${fair:,.2f} | ${edge:,.2f} | ${best:,.2f} |")
        out.append("")

    for rule in ("member", "sport"):
        moves = [(d, m) for f in funds for d, m in idle_updates(s, f, rule == "sport")]
        big = max((abs(m) for _, m in moves), default=0.0)
        late = max((abs(m) for d, m in moves if d >= s.days[0][:8] + "20"), default=0.0)
        out.append(f"- Closed for '{rule}' games: {len(moves)} index-updates where the unit was open right up to an "
                   f"update that moved its NAV; largest move {big:.2%} ({late:.2%} from the 20th of the first "
                   "month on; the early ones include athletes whose listed team was out of date after offseason "
                   "moves).")
    out += ["", "## News before kickoff (a member ruled out)", "",
            "Selling before kickoff on the news and buying back after the update, $10,000 each time; the drag is "
            "only the ruled-out members' fall, so this is what the news alone is worth.", "",
            "| Spread | Index-days it beat the spread | Saved, all indexes | Athlete-games it beat the spread "
            "(athletes trade at 4%) | Saved, athletes |", "|---|---:|---:|---:|---:|"]
    an, asv = inactive_news_athletes(s, 0.04)
    for sp in [float(x) for x in args.spreads.split(",")]:
        r = [inactive_news(s, f, sp) for f in funds]
        out.append(f"| {sp:.0%} | {sum(x[0] for x in r)} | ${sum(x[1] for x in r):,.2f} | {an} | ${asv:,.2f} |")
    out += ["", "For the stale-price and re-check rows above, Made is the number that matters: it is money from "
            "knowing a result the price hasn't caught up with (Fair counts only the holdings' own fair-value return).",
            "", "Not covered: NBA and NHL (no games yet), the season's last weeks and the offseason (data ends "
            f"{s.through}), player-to-player trades of units (zero-sum between players), real order timing within "
            "an open window, the universal market's smaller cash, and news known before kickoff (injuries)."]
    text = "\n".join(out) + "\n"
    print(text)
    if args.out:
        open(args.out, "w").write(text)
    return text


if __name__ == "__main__":
    main()
