-- 014 (1 Dec 2026): index tickers end in their sport (HOU.NFL, HOU.NBA, EAST.NHL) instead of .X.
--
-- Justin, 1 Dec: clicking the Houston Texans index opened the Houston Rockets. Tickers were unique only within a
-- season, so HOU.X was both the Texans (nfl-2026) and the Rockets (nba-2027), and EAST.X, WEST.X, ATC.X, CEN.X and
-- PAC.X were both NBA and NHL; a league trading several sports (both live ones do) found the first. Trades, holdings,
-- orders and weights point at an index's id, never its ticker, and no report had printed an index yet, so renaming
-- the rows changes nothing else. Listing (robot_list_indexes) makes the new form from now on.

update public.athletes a set ticker = g.code || '.' || g.sport
  from public.index_groups g
 where g.id = a.index_group and a.ticker is distinct from g.code || '.' || g.sport;

create or replace function public.robot_list_indexes(p_season text) returns int
  language plpgsql security definer set search_path = '' as $$
declare
  s public.seasons;
  g public.index_groups;
  v_n int;
  v_id text;
  v_listed int := 0;
  v_now timestamptz := clock_timestamp();
begin
  select * into s from public.seasons where id = p_season;
  if s.id is null then
    raise exception 'No season %.', p_season;
  end if;
  perform pg_advisory_xact_lock(hashtextextended('robot:' || p_season, 0));
  for g in select * from public.index_groups where sport = s.sport order by sort, id loop
    continue when exists (select 1 from public.athletes where season_id = p_season and index_group = g.id);
    select count(*) into v_n from public.athletes
     where season_id = p_season and index_group is null and team = any (g.teams);
    continue when v_n = 0 or (g.kind = 'team' and v_n < 4);
    v_id := p_season || ':ix-' || replace(g.id, ':', '-');
    insert into public.athletes (id, season_id, espn_id, ticker, name, team, pos, grp, prior_ppg, prior_ptg,
                                 start_price, step_shares, fair_value, index_group)
    values (v_id, p_season, 'ix-' || replace(g.id, ':', '-'), g.code || '.' || g.sport, g.name, 'INDEX', g.kind, 'INDEX', 0, 0,
            100, (s.economy -> 'market_maker' ->> 'dollars_per_step')::double precision * v_n / 100, 100, g.id);
    insert into public.index_updates (index_id, seq, day, at, nav, members) values (v_id, 1, null, v_now, 100, v_n);
    insert into public.index_weights (index_id, seq, athlete_id, shares_per_unit)
    select v_id, 1, a.id, 100.0::double precision / (v_n * a.fair_value)
      from public.athletes a where a.season_id = p_season and a.index_group is null and a.team = any (g.teams);
    v_listed := v_listed + 1;
  end loop;
  return v_listed;
end $$;


revoke execute on function public.robot_list_indexes(text) from public, anon, authenticated;
grant execute on function public.robot_list_indexes(text) to service_role;
