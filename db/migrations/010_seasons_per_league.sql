-- 010 (1 Dec 2026): leagues that trade several sports (MILESTONE_3_PLAN.md, step 3). Numbered 010 because 007 and
-- 008 are taken and 009_indexes.sql waits on branch `indexes`; nothing here touches what 009 makes.
--
-- 1. One overnight report per sport. robot_day wrote one report per league per day, keyed on (league, day), so in a
--    league trading the NFL, NBA and NHL the last sport's report for a day replaced the others. Reports now carry the
--    season they are for and are keyed on (league, day, season). Every report already written is for its league's
--    only season, so it is labelled with that season. A row written without a season (an older robot, a test) is
--    labelled with its league's first season, so nothing that writes reports today breaks.
-- 2. create_league can take several seasons: create_league(name, seasons[], starts, ends, display name). The
--    one-season create_league(name, season, ...) is unchanged, so today's site keeps working.
-- 3. add_league_season(league, season): adds a sport to a league. Only the secret key can call it (an admin step):
--    adding NBA and NHL to a running league changes that league's game, so it is a decision, not a button.
--
-- robot_day below is 007's, unchanged but for the report's season (the insert and its on conflict target). Its
-- signature is the same, so every robot version that calls it keeps working.

-- 1. Reports per sport
alter table public.reports add column season_id text references public.seasons;
update public.reports r set season_id = m.seasons[1] from public.markets m where m.id = r.market_id;

create function private.report_season() returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if new.season_id is null then
    select m.seasons[1] into new.season_id from public.markets m where m.id = new.market_id;
  end if;
  return new;
end $$;
create trigger reports_have_a_season before insert on public.reports
  for each row execute function private.report_season();

alter table public.reports alter column season_id set not null;
alter table public.reports drop constraint reports_pkey;
alter table public.reports add primary key (market_id, day, season_id);

create or replace function public.robot_day(p_season text, p_day date, p jsonb) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare
  v_games text[];
  v_done int;
  v_now timestamptz;
  v_bad text;
  m uuid;
  v_fills jsonb;
  v_all_fills int := 0;
  v_leagues int := 0;
begin
  perform pg_advisory_xact_lock(hashtextextended('robot:' || p_season, 0));
  v_now := clock_timestamp();
  select array_agg(x order by x) into v_games from jsonb_array_elements_text(p -> 'games') x;
  if v_games is null then
    raise exception 'No games sent for %.', p_day;
  end if;
  if (select count(*) from public.games where id = any (v_games) and season_id = p_season and day = p_day)
     <> cardinality(v_games) then
    raise exception 'The games sent aren''t all % games on %.', p_season, p_day;
  end if;
  select count(*) into v_done from public.games where id = any (v_games) and processed_at is not null;
  if v_done = cardinality(v_games) then
    return jsonb_build_object('day', p_day, 'skipped', true);
  elsif v_done > 0 then
    raise exception 'Some of the games sent for % are already processed.', p_day;
  end if;

  -- 1. Stat lines and per-share payouts.
  if exists (select 1 from jsonb_to_recordset(p -> 'stat_lines') r (game_id text, athlete_id text)
              left join public.athletes a on a.id = r.athlete_id and a.season_id = p_season
             where not r.game_id = any (v_games) or a.id is null) then
    raise exception 'A stat line isn''t for one of the day''s games and the season''s athletes.';
  end if;
  insert into public.stat_lines (game_id, athlete_id, team, stats, points)
  select r.game_id, r.athlete_id, r.team, r.stats, r.points
  from jsonb_to_recordset(p -> 'stat_lines') r (game_id text, athlete_id text, team text, stats jsonb,
                                                points double precision);
  insert into public.payouts (game_id, athlete_id, points, boost, per_share, record_time, paid_at)
  select r.game_id, r.athlete_id, r.points, r.boost, r.per_share, g.kickoff, v_now
  from jsonb_to_recordset(p -> 'payouts') r (game_id text, athlete_id text, points double precision,
                                             boost double precision, per_share double precision)
  join public.games g on g.id = r.game_id;
  if exists (select 1 from public.payouts where game_id = any (v_games) and per_share < 0) then
    raise exception 'A per-share payout is below zero.';
  end if;

  -- 2. Dividends, checked against our own count first.
  with sent as (
    select * from jsonb_to_recordset(p -> 'dividends')
      r (market_id uuid, game_id text, athlete_id text, member_id uuid, shares bigint, cents bigint)),
  kicks as (
    select distinct g.kickoff from public.games g where g.id = any (v_games)),
  held as (
    select k.kickoff, h.* from kicks k cross join lateral private.holders_at_time(p_season, p_day, k.kickoff) h),
  want as (
    select h.market_id, pay.game_id, h.athlete_id, h.member_id, h.shares, pay.per_share
    from public.payouts pay
    join public.games g on g.id = pay.game_id
    join held h on h.kickoff = g.kickoff and h.athlete_id = pay.athlete_id
    where pay.game_id = any (v_games)),
  bad as (
    select coalesce(w.member_id, s.member_id)::text || ' ' || coalesce(w.athlete_id, s.athlete_id) || ' '
           || coalesce(w.game_id, s.game_id) || ': ' ||
           case when s.member_id is null then 'holder not paid'
                when w.member_id is null then 'not a holder at record time'
                when s.shares <> w.shares then 'sent ' || s.shares || ' shares, held ' || w.shares
                else 'sent ' || s.cents || ' cents for ' || w.shares * w.per_share * 100 end as what
    from want w full join sent s using (market_id, game_id, athlete_id, member_id)
    where s.member_id is null or w.member_id is null or s.shares <> w.shares
       or abs(s.cents - w.shares * w.per_share * 100) > 0.5 + 1e-6)
  select string_agg(what, '; ' order by what) into v_bad from (select what from bad limit 10) b;
  if v_bad is not null then
    raise exception 'Dividends don''t match the holdings at record time: %', v_bad;
  end if;
  insert into public.dividends (market_id, game_id, athlete_id, member_id, shares, cents)
  select r.market_id, r.game_id, r.athlete_id, r.member_id, r.shares, r.cents
  from jsonb_to_recordset(p -> 'dividends')
    r (market_id uuid, game_id text, athlete_id text, member_id uuid, shares int, cents bigint);

  -- 3. Fair values, groups, re-checks; the games are processed.
  update public.athletes a set team = r.team, fair_value = r.fair_value
    from jsonb_to_recordset(p -> 'athletes') r (id text, team text, fair_value double precision)
   where a.id = r.id and a.season_id = p_season;
  if exists (select 1 from public.athletes where season_id = p_season and not fair_value > 0) then
    raise exception 'A fair value isn''t above zero.';
  end if;
  update public.groups g set multiplier = r.multiplier
    from jsonb_to_recordset(p -> 'groups') r (name text, multiplier double precision)
   where g.season_id = p_season and g.name = r.name;
  insert into public.group_checks (season_id, week, grp, actual, promised, ratio, multiplier)
  select p_season, r.week, r.grp, r.actual, r.promised, r.ratio, r.multiplier
  from jsonb_to_recordset(p -> 'group_checks') r (week int, grp text, actual double precision,
                                                  promised double precision, ratio double precision,
                                                  multiplier double precision);
  insert into public.fair_values (day, athlete_id, fair_value)
  select p_day, r.athlete_id, r.fair_value
  from jsonb_to_recordset(p -> 'fair_values') r (athlete_id text, fair_value double precision)
  join public.athletes a on a.id = r.athlete_id and a.season_id = p_season
  on conflict (day, athlete_id) do update set fair_value = excluded.fair_value;
  update public.games set processed_at = v_now where id = any (v_games);

  -- 4 and 5. Sweep every open league; report to every league that pays for the day.
  for m in select id from public.markets
            where p_season = any (seasons) and (closed_at is null or p_day between starts_on and ends_on)
            order by id loop
    v_fills := public.sweep_league(m);
    v_all_fills := v_all_fills + jsonb_array_length(v_fills);
    continue when not exists (select 1 from public.markets where id = m and p_day between starts_on and ends_on);
    v_leagues := v_leagues + 1;
    insert into public.reports (market_id, day, season_id, made_at, body)
    values (m, p_day, p_season, v_now, coalesce(p -> 'report', '{}') || jsonb_build_object(
      'players', (select coalesce(jsonb_agg(r order by r.net_worth_cents desc, r.display_name), '[]') from (
          select mb.id as member_id, mb.display_name,
                 coalesce((select sum(d.cents) from public.dividends d
                            where d.member_id = mb.id and d.game_id = any (v_games)), 0)::bigint as dividend_cents,
                 private.cash(mb.id) as cash_cents,
                 private.cash(mb.id) + coalesce((select sum(h.value_cents) from private.holdings(mb.id) h), 0)::bigint
                   as net_worth_cents
          from public.members mb where mb.market_id = m) r),
      'busiest', (select coalesce(jsonb_agg(b order by b.shares desc, b.ticker), '[]') from (
          select a.ticker, a.name, sum(t.shares)::bigint as shares, count(*) as trades
          from public.trades t join public.athletes a on a.id = t.athlete_id
          where t.market_id = m and private.eastern_day(t.at) = p_day
          group by a.ticker, a.name order by sum(t.shares) desc, a.ticker limit 5) b),
      'overnight_fills', (select coalesce(jsonb_agg(f.x || jsonb_build_object(
            'athlete_id', o.athlete_id, 'ticker', a.ticker, 'display_name', mb.display_name, 'kind', o.kind,
            'limit_cents', o.limit_cents) order by f.n), '[]')
          from jsonb_array_elements(v_fills) with ordinality f (x, n)
          join public.orders o on o.id = (f.x ->> 'order_id')::bigint
          join public.athletes a on a.id = o.athlete_id
          join public.members mb on mb.id = o.member_id)))
    on conflict (market_id, day, season_id) do update set made_at = excluded.made_at, body = excluded.body;
  end loop;

  insert into public.robot_status (season_id, last_day) values (p_season, p_day)
  on conflict (season_id) do update set last_day = greatest(robot_status.last_day, excluded.last_day);

  return jsonb_build_object('day', p_day, 'games', cardinality(v_games),
    'stat_lines', (select count(*) from public.stat_lines where game_id = any (v_games)),
    'dividends', (select count(*) from public.dividends where game_id = any (v_games)),
    'dividend_cents', (select coalesce(sum(cents), 0) from public.dividends where game_id = any (v_games)),
    'fills', v_all_fills, 'reports', v_leagues);
end $$;

-- 2. A league trading several sports. Starting cash and the market maker's settings come from the first season.
create function public.create_league(p_name text, p_seasons text[], p_starts_on date, p_ends_on date,
                                     p_display_name text) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare s public.seasons; mk public.markets; r public.members; v_seasons text[];
begin
  if (select auth.uid()) is null then
    raise exception 'Sign in first.';
  end if;
  if p_name is null or length(trim(p_name)) not between 1 and 40 then
    raise exception 'Choose a league name of 1 to 40 characters.';
  end if;
  select array_agg(x order by o) into v_seasons
    from (select distinct on (x) x, o from unnest(p_seasons) with ordinality u (x, o) order by x, o) d;
  if v_seasons is null or cardinality(v_seasons) = 0 then
    raise exception 'Choose at least one sport.';
  end if;
  if exists (select 1 from unnest(v_seasons) x where not exists (select 1 from public.seasons where id = x)) then
    raise exception 'No such season.';
  end if;
  select * into s from public.seasons where id = v_seasons[1];
  if p_starts_on is null or p_starts_on < private.eastern_day(now()) then
    raise exception 'The start date must be today or later.';
  end if;
  if p_ends_on is null or p_ends_on < p_starts_on then
    raise exception 'The end date must be on or after the start date.';
  end if;
  insert into public.markets (name, join_code, created_by, starts_on, ends_on, seasons, starting_cents, mm)
  values (trim(p_name), private.new_code(), (select auth.uid()), p_starts_on, p_ends_on, v_seasons,
          round((s.economy->>'starting_cash')::numeric * 100)::bigint, s.economy->'market_maker')
  returning * into mk;
  r := private.add_member(mk, p_display_name);
  return jsonb_build_object('market_id', mk.id, 'join_code', mk.join_code, 'member_id', r.id);
end $$;

-- 3. Add a sport to a league (secret key only). Adding one it already trades changes nothing.
create function public.add_league_season(p_market uuid, p_season text) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare mk public.markets;
begin
  if not exists (select 1 from public.seasons where id = p_season) then
    raise exception 'No such season.';
  end if;
  perform private.lock_league(p_market);
  select * into mk from public.markets where id = p_market;
  if mk.id is null then
    raise exception 'No such league.';
  end if;
  if not p_season = any (mk.seasons) then
    update public.markets set seasons = seasons || p_season where id = p_market returning * into mk;
  end if;
  return jsonb_build_object('market_id', mk.id, 'seasons', to_jsonb(mk.seasons));
end $$;

revoke execute on function public.create_league(text, text[], date, date, text),
  public.add_league_season(uuid, text), private.report_season() from public, anon, authenticated;
grant execute on function public.create_league(text, text[], date, date, text) to authenticated;
grant execute on function public.add_league_season(uuid, text) to service_role;
