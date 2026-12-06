"""Set every index's weights now, between overnight updates, without moving any unit's value.

  python3 tools/index_reweight.py test             every season with indexes, on the test project
  python3 tools/index_reweight.py live --dry-run   only print what it would do (the database checks it, writes nothing)
  python3 tools/index_reweight.py live --yes-live  write on the live project (friends' game); refused without the flag

Made for 1 Dec 2026: the indexes went live at equal weight (012) and switched to fair-value weights capped at 25%
(013) the same evening. Without this they would keep their listing weights until the first update after their sport
plays (NFL: Friday 4 Dec). Justin asked to update them at once.

For each season, in ONE transaction holding the robot's lock for that season (so it can't meet a robot run):
  1. Python works out each index's new weights from today's fair values and members (engine/indexes.step with no
     games, so the NAV is the current weights' value: unchanged, since no fair value moved);
  2. the database checks them with private.index_problems, the same check robot_index_day makes every night (NAV,
     members, the 25% cap); any problem and nothing is written;
  3. one new index_updates row per index (day null: a reweight, not a game day; NAV and members) and its weights.
Safe to run again: a second run writes another identical reweight.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from engine import indexes as I  # noqa: E402
from engine.online import Management, Project  # noqa: E402
from tools import live_guard  # noqa: E402


def weights_now(p, season):
    """[{index_id, athlete_id, shares_per_unit}] for every index of the season, and their NAVs."""
    d = p.rpc("robot_season", p_season=season)
    fair = {a["espn_id"]: float(a["fair_value"]) for a in d["athletes"]}
    team = {a["espn_id"]: a["team"] for a in d["athletes"]}
    rows, navs = [], {}
    for x in I.from_season(d) or []:
        nav, _, w = I.step(x["weights"], x["nav"], fair, {}, [a for a, t in team.items() if t in x["teams"]])
        navs[x["id"]] = (x["nav"], nav, len(w))
        rows += [{"index_id": x["id"], "athlete_id": f"{season}:{a}", "shares_per_unit": s} for a, s in sorted(w.items())]
    return rows, navs


SQL = """
begin;
select pg_advisory_xact_lock(hashtextextended('robot:' || {season}, 0));
do $do$
declare v_bad text[] := private.index_problems({season}, '{{}}'::text[], {weights});
begin
  if cardinality(v_bad) > 0 then
    raise exception 'Refused, nothing written: %', array_to_string(v_bad, '; ');
  end if;
end $do$;
{write}
"""

WRITE = """
insert into public.index_updates (index_id, seq, day, at, nav, members)
select a.id, u.seq + 1, null, clock_timestamp(), a.fair_value,
       (select count(*) from jsonb_to_recordset({weights}) r (index_id text) where r.index_id = a.id)
  from public.athletes a
  cross join lateral (select max(seq) as seq from public.index_updates where index_id = a.id) u
 where a.season_id = {season} and a.index_group is not null;
insert into public.index_weights (index_id, seq, athlete_id, shares_per_unit)
select r.index_id, (select max(seq) from public.index_updates where index_id = r.index_id), r.athlete_id,
       r.shares_per_unit
  from jsonb_to_recordset({weights}) r (index_id text, athlete_id text, shares_per_unit double precision);
commit;
"""


def lit(text):
    return "'" + text.replace("'", "''") + "'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", choices=("test", "live"))
    ap.add_argument("--season", action="append")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes-live", action="store_true", help="needed to write on the live project")
    args = ap.parse_args()
    if not args.dry_run:
        live_guard.require(args.target, args.yes_live, "index_reweight.py")
    p = Project(args.target)
    m = Management(p.ref)
    seasons = args.season or sorted({a["season_id"] for a in p.select("athletes", index_group="not.is.null")})
    for season in seasons:
        rows, navs = weights_now(p, season)
        moved = [i for i, (before, after, _) in navs.items() if abs(before - after) > 1e-9 * max(1, abs(after))]
        if moved:
            sys.exit(f"{season}: a fair value moved since the last update, so the weights would change these NAVs: "
                     f"{', '.join(moved[:5])}. Let the robot's update do it instead.")
        weights = lit(json.dumps(rows)) + "::jsonb"
        sql = SQL.format(season=lit(season), weights=weights,
                         write="rollback;" if args.dry_run else WRITE.format(season=lit(season), weights=weights))
        m.sql(sql)
        capped = sum(1 for i, (_, _, n) in navs.items() if n > 4)
        print(f"{season}: {len(navs)} indexes, {len(rows)} weights "
              + ("checked by the database (dry run, nothing written)." if args.dry_run else
                 f"set; NAVs unchanged; {capped} indexes have more than 4 members, so their stars now count more."))


if __name__ == "__main__":
    main()
