-- 018 (25 Dec 2026): a game set aside and paid late is added to its day's report instead of replacing it. Numbered 018
-- because 015 to 017 are taken on other branches; it needs only 010 and works with or without them.
--
-- robot_day writes one report per league, day and season, "on conflict do update set body = excluded.body". A second
-- write for a day only happens when a game set aside that day (robot_set_aside) is paid on a later run, and that run's
-- report knows only the late game: the day's other games, and what they paid, went from the page and from the week's total.
--
-- This is a trigger on that update, so robot_day, robot_index_day and everything that moves money stay as they are, and
-- no robot or site version needs to change. To undo it: drop trigger reports_keep_the_day on public.reports.
--
-- The merged report:
--   players          dividends for all the day's games, added up from the dividends table (so they always match the cash
--                    paid); cash and net worth as of this last write, the same moment as made_at
--   games            both lists
--   top_dividends    the ten biggest of both
--   gainers, losers  the five biggest of both, one line an athlete (his bigger move)
--   indexes          each index's move from the day's first update, and all it paid a unit for the day's games
--   group_checks, overnight_fills   both lists (each run has its own)
--   anything else    the late run's (busiest is counted afresh for the day every time)
-- The first write of a day is an insert and isn't touched. Nor is a correction by hand that leaves made_at alone.
-- Stored prices (fair_values) aren't changed here: the late run still writes its prices under the late game's day.

create function private.merge_late_report() returns trigger language plpgsql set search_path = '' as $$
declare
  a jsonb := old.body;
  b jsonb := new.body;
begin
  new.body := a || b || jsonb_build_object(
    'players', (select coalesce(jsonb_agg(p.x || jsonb_build_object('dividend_cents', coalesce((
          select sum(d.cents) from public.dividends d join public.games g on g.id = d.game_id
           where d.member_id = (p.x ->> 'member_id')::uuid and d.market_id = new.market_id
             and g.day = new.day and g.season_id = new.season_id), 0)::bigint) order by p.n), '[]')
        from jsonb_array_elements(b -> 'players') with ordinality p (x, n)),
    'games', (select coalesce(jsonb_agg(distinct x), '[]')
        from jsonb_array_elements(coalesce(a -> 'games', '[]') || coalesce(b -> 'games', '[]')) x),
    'top_dividends', (select coalesce(jsonb_agg(t.x order by (t.x ->> 'per_share')::float8 desc, t.n), '[]') from (
        select x, n from jsonb_array_elements(coalesce(a -> 'top_dividends', '[]') || coalesce(b -> 'top_dividends', '[]'))
          with ordinality u (x, n) order by (x ->> 'per_share')::float8 desc, n limit 10) t),
    'gainers', (select coalesce(jsonb_agg(t.x order by (t.x ->> 'change')::float8 desc), '[]') from (
        select x from (select distinct on (x ->> 'ticker') x
            from jsonb_array_elements(coalesce(a -> 'gainers', '[]') || coalesce(b -> 'gainers', '[]')) x
           order by x ->> 'ticker', (x ->> 'change')::float8 desc) one
         order by (x ->> 'change')::float8 desc limit 5) t),
    'losers', (select coalesce(jsonb_agg(t.x order by (t.x ->> 'change')::float8), '[]') from (
        select x from (select distinct on (x ->> 'ticker') x
            from jsonb_array_elements(coalesce(a -> 'losers', '[]') || coalesce(b -> 'losers', '[]')) x
           order by x ->> 'ticker', (x ->> 'change')::float8) one
         order by (x ->> 'change')::float8 limit 5) t),
    'group_checks', coalesce(a -> 'group_checks', '[]') || coalesce(b -> 'group_checks', '[]'),
    'overnight_fills', coalesce(a -> 'overnight_fills', '[]') || coalesce(b -> 'overnight_fills', '[]'));
  if a ? 'indexes' or b ? 'indexes' then
    new.body := new.body || jsonb_build_object('indexes', (
      select coalesce(jsonb_agg(coalesce(o.x, l.x) || jsonb_build_object('dividend_per_unit',
               coalesce((o.x ->> 'dividend_per_unit')::float8, 0) + coalesce((l.x ->> 'dividend_per_unit')::float8, 0))
               order by o.n, l.n), '[]')
        from jsonb_array_elements(coalesce(a -> 'indexes', '[]')) with ordinality o (x, n)
        full join jsonb_array_elements(coalesce(b -> 'indexes', '[]')) with ordinality l (x, n)
          on l.x ->> 'ticker' = o.x ->> 'ticker'));
  end if;
  return new;
end $$;

create trigger reports_keep_the_day before update on public.reports
  for each row when (new.made_at is distinct from old.made_at) execute function private.merge_late_report();

revoke execute on function private.merge_late_report() from public, anon, authenticated;
