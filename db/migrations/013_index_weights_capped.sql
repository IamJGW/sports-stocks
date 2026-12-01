-- 013 (1 Dec 2026): index units weighted by fair value with a cap, like QQQ (Justin, 1 Dec: "Let's do that middle
-- option ... similar to QQQ"). It replaces 012's equal weight on the same evening 012 went live, before anyone held a
-- unit.
--
-- At every overnight update a member's share of a unit's value follows his fair value, and nobody is above 25% of it
-- (config/divisions.json max_weight). A capped member's excess goes to the others in proportion to their fair values,
-- until nobody is over. With fewer than 4 members every member gets the same share. The reset still never moves NAV,
-- and listing (robot_list_indexes) still starts every member equal; the first update reweights.
--
-- Only the robot's check changes: private.index_problems now accepts exactly those weights (engine/indexes.shares)
-- and refuses equal weights. NAV and dividend checks are 012's, unchanged. The robot (engine/robot.py) and this file go
-- live together, between robot runs: either one alone would make the robot stop.
--
-- The rule, written so SQL can check it without redoing the arithmetic: with s = shares per unit x fair value / NAV
-- for each member and cap = greatest(0.25, 1 / members),
--   1. the shares add up to the whole unit;
--   2. nobody is above cap;
--   3. everyone below cap holds the same shares per unit (so his share is in proportion to his fair value);
--   4. everyone at cap would have been above it at that rate.
-- Exactly one set of weights passes all four.

create or replace function private.index_problems(p_season text, p_games text[], p_weights jsonb) returns text[]
  language sql stable set search_path = '' set extra_float_digits = 1 as $$
  with x as (
    select a.id, a.fair_value as nav, g.teams,
           (select max(seq) from public.index_updates u where u.index_id = a.id) as seq
      from public.athletes a join public.index_groups g on g.id = a.index_group where a.season_id = p_season),
  prev as (
    select x.id as index_id, w.athlete_id, w.shares_per_unit as spu
      from x join public.index_weights w on w.index_id = x.id and w.seq = x.seq),
  nav_want as (
    select x.id, x.nav,
           coalesce((select sum(p.spu * m.fair_value) from prev p join public.athletes m on m.id = p.athlete_id
                      where p.index_id = x.id),
                    (select u.nav from public.index_updates u where u.index_id = x.id and u.seq = x.seq)) as want
      from x),
  pay_want as (
    select p.index_id, pay.game_id, sum(p.spu * pay.per_share) as want
      from prev p join public.payouts pay on pay.athlete_id = p.athlete_id and pay.game_id = any (p_games)
     group by p.index_id, pay.game_id),
  pay_got as (
    select pay.athlete_id as index_id, pay.game_id, pay.per_share as got
      from public.payouts pay join x on x.id = pay.athlete_id where pay.game_id = any (p_games)),
  sent as (
    select r.index_id, r.athlete_id, r.shares_per_unit as spu
      from jsonb_to_recordset(coalesce(p_weights, '[]'))
             r (index_id text, athlete_id text, shares_per_unit double precision)),
  mem as (
    select x.id as index_id, x.nav, m.id as athlete_id, m.fair_value,
           count(*) over (partition by x.id) as n
      from x join public.athletes m on m.season_id = p_season and m.index_group is null and m.team = any (x.teams)),
  ws as (
    select m.index_id, m.athlete_id, m.nav, m.fair_value, s.spu, s.spu * m.fair_value / m.nav as share,
           greatest(0.25::double precision, 1.0::double precision / m.n) as cap
      from mem m join sent s using (index_id, athlete_id)),
  rate as (                                     -- shares per unit of the members below the cap
    select index_id, max(spu) as r from ws where share < cap * (1 - 1e-9) group by index_id),
  bad (what) as (
    select 'NAV of ' || id || ': stored ' || nav || ', the weights give ' || want from nav_want
     where abs(nav - want) > 1e-9 * greatest(1, abs(want))
    union all
    select 'dividend of ' || coalesce(w.index_id, g.index_id) || ' in ' || coalesce(w.game_id, g.game_id) || ': sent '
           || coalesce(g.got, 0) || ', the weights give ' || coalesce(w.want, 0)
      from pay_want w full join pay_got g using (index_id, game_id)
     where abs(coalesce(g.got, 0) - coalesce(w.want, 0)) > 1e-9 * greatest(1, abs(coalesce(w.want, 0)))
        or (g.got is null and w.want > 0) or (w.want is null and g.got is not null) or g.got = 0
    union all
    select 'weights of ' || coalesce(m.index_id, s.index_id) || ': ' || coalesce(m.athlete_id, s.athlete_id) || ' '
           || case when s.index_id is null then 'is a member but has no weight'
                   else 'has a weight but is not a member' end
      from mem m full join sent s using (index_id, athlete_id)
     where m.index_id is null or s.index_id is null
    union all
    select 'weights of ' || index_id || ' add up to ' || sum(share) || ' of the unit, not all of it' from ws
     group by index_id having abs(sum(share) - 1) > 1e-9
    union all
    select 'weights of ' || ws.index_id || ': ' || athlete_id || ' is ' || share || ' of the unit, above the cap '
           || cap from ws where share > cap * (1 + 1e-9)
    union all
    select 'weights of ' || ws.index_id || ': ' || athlete_id || ' is below the cap but not weighted by fair value'
      from ws join rate using (index_id)
     where ws.share < ws.cap * (1 - 1e-9) and abs(ws.spu - rate.r) > 1e-9 * rate.r
    union all
    select 'weights of ' || ws.index_id || ': ' || athlete_id || ' is held at the cap but his fair value is under it'
      from ws join rate using (index_id)
     where ws.share >= ws.cap * (1 - 1e-9) and rate.r * ws.fair_value / ws.nav < ws.cap * (1 - 1e-9)
    union all
    select 'weights sent for ' || s.index_id || ', which is not an index of ' || p_season from sent s
     where not exists (select 1 from x where x.id = s.index_id))
  select coalesce(array_agg(what order by what), '{}') from (select what from bad limit 20) b;
$$;

revoke execute on function private.index_problems(text, text[], jsonb) from public, anon, authenticated;
