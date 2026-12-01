"""The index groups (team, division, conference) from config/divisions.json, and the SQL rows migration 012 holds.

  python3 tools/index_groups.py      print the insert block for a migration
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    return json.load(open(os.path.join(ROOT, "config", "divisions.json")))


def groups():
    """[(id, sport, kind, code, name, teams, sort)], conferences first, then divisions, then teams."""
    d, out = load(), []
    for sport, s in d["sports"].items():
        sp = sport.lower()
        for conf, divs in s["conferences"].items():
            teams = sorted(t for _, (_, ts) in divs.items() for t in ts)
            out.append((f"{sp}:{conf}", sport, "conference", conf, s["conference_names"][conf], teams, 1))
            for code, (name, ts) in divs.items():
                out.append((f"{sp}:{code}", sport, "division", code, name, sorted(ts), 2))
        for code, name in s["teams"].items():
            out.append((f"{sp}:team:{code}", sport, "team", code, name, [code], 3))
    return out


def sql_rows():
    q = lambda s: "'" + s.replace("'", "''") + "'"
    lines = [f"  ({q(i)}, {q(sp)}, {q(k)}, {q(c)}, {q(n)}, array[{', '.join(q(t) for t in ts)}], {o})"
             for i, sp, k, c, n, ts, o in groups()]
    return ("insert into public.index_groups (id, sport, kind, code, name, teams, sort) values\n"
            + ",\n".join(lines) + ";\n")


if __name__ == "__main__":
    print(sql_rows(), end="")


def level(start, days):
    """Reference for private.index_series: start {athlete: start price}; days [{athlete: (fair value, dividend)}]
    for the members that day. Returns [(level with dividends, prices only)], each from 100."""
    last, tot, pr, out = dict(start), 100.0, 100.0, []
    for d in days:
        tot *= sum((fv + dv) / last[a] for a, (fv, dv) in d.items()) / len(d)
        pr *= sum(fv / last[a] for a, (fv, _) in d.items()) / len(d)
        last.update({a: fv for a, (fv, _) in d.items()})
        out.append((tot, pr))
    return out
