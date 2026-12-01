-- 011 (1 Dec 2026): achievements kept on the server, plus a universal-market set.
--
-- Until now the Profile tab worked achievements out on the phone each time, so the ones about how you stand right now
-- (Big Bet, In the Green, Up 10%, Podium, Top of the Table) went away again when you sold or slipped. Now the
-- database works them out and keeps a row for each one earned. Phones only read their own rows; nobody's phone can
-- claim one (the universal market is open to everyone, so a phone's word counts for nothing). Rows are only ever
-- added: nothing here deletes or changes one.
--
-- When: the earliest moment the data proves (first trade, the 5th game paid, the day the account history first
-- crossed a line...). Where the rows can't prove an earlier time (current holdings and ranks), it is the moment it
-- was noticed: the phone's refresh or the robot's nightly pass, whichever comes first.
--
-- 009 (branch indexes) and 010 (branch nba-nhl) land on live after this file, so nothing here touches robot_day,
-- reports, create_league or the index tables. Badges only: no prizes.

create table public.achievements (
  user_id uuid not null references auth.users,
  achievement_id text not null check (achievement_id ~ '^[a-z0-9-]{1,24}$'),
  earned_at timestamptz not null default now(),
  market_id uuid references public.markets,     -- the universal market for its set; null for the ones that count
                                                -- every league
  primary key (user_id, achievement_id)
);

alter table public.achievements enable row level security;
create policy "own achievements only" on public.achievements for select to authenticated
  using (user_id = (select auth.uid()));

-- The value-by-day sums look up each athlete's latest fair value before a day; the primary key starts with the day.
create index if not exists fair_values_by_athlete on public.fair_values (athlete_id, day);

-- A member's value at the end of each Eastern day since joining: the same sums as public.account_history (008), for
-- any member rather than only the caller's own. Today's row uses the current fair value, so it equals net worth.
create function private.worth_by_day(p_member uuid) returns table (day date, value_cents bigint)
  language plpgsql stable set search_path = '' as $$
#variable_conflict use_column
declare
  me public.members;
  v_today date := private.eastern_day(now());
begin
  select * into me from public.members where id = p_member;
  if me.id is null then
    return;
  end if;
  return query
    with mv as (
      select private.eastern_day(t.at) as day, t.athlete_id,
             (case when t.buyer_id = me.id then t.shares else -t.shares end)::bigint as shares,
             (case when t.buyer_id = me.id then -t.cents else t.cents end)::bigint as cash
        from public.trades t where t.market_id = me.market_id and (t.buyer_id = me.id or t.seller_id = me.id)),
    dv as (
      select private.eastern_day(p.paid_at) as day, d.cents::bigint as cash
        from public.dividends d join public.payouts p on p.game_id = d.game_id and p.athlete_id = d.athlete_id
       where d.member_id = me.id),
    days as (
      select g::date as day
        from generate_series(least(private.eastern_day(me.joined_at), v_today), v_today, interval '1 day') g),
    cash as (
      select s.day, me.starting_cents
               + coalesce((select sum(mv.cash) from mv where mv.day <= s.day), 0)
               + coalesce((select sum(dv.cash) from dv where dv.day <= s.day), 0) as cents
        from days s),
    held as (
      select s.day, mv.athlete_id, sum(mv.shares) as shares
        from days s join mv on mv.day <= s.day
       group by s.day, mv.athlete_id having sum(mv.shares) > 0),
    worth as (
      select h.day, sum(round(h.shares * coalesce(
               case when h.day = v_today then a.fair_value end,
               (select f.fair_value from public.fair_values f
                 where f.athlete_id = h.athlete_id and f.day < h.day order by f.day desc limit 1),
               a.start_price) * 100))::bigint as cents
        from held h join public.athletes a on a.id = h.athlete_id
       group by h.day)
    select c.day, (c.cents + coalesce(w.cents, 0))::bigint from cash c left join worth w on w.day = c.day;
end $$;

-- The last second of an Eastern day (or now, for today): when a day's closing value first showed.
create function private.day_end(d date) returns timestamptz language sql stable set search_path = '' as $$
  select least(now(), ((d + 1)::timestamp at time zone 'America/New_York') - interval '1 second');
$$;

-- Work out every achievement for one player from the final rows and add the newly earned ones. Returns their ids.
-- The general set counts every league, the universal market included; the u- set counts only the universal market.
-- The ids and rules match ACHIEVEMENTS in web/me.js, which shows progress toward the ones not yet earned.
-- p_universal: which market counts as the universal one; only the online tests pass it (a pretend league), so they
-- never trade in the real universal market.
create function private.award_achievements(p_user uuid, p_universal uuid default null) returns jsonb
  language plpgsql set search_path = '' as $$
declare
  v_new jsonb;
  v_uni uuid := coalesce(p_universal, (select id from public.markets where kind = 'universal'));
  v_hist boolean;
  v_hist_uni boolean;
begin
  if p_user is null then
    return '[]';
  end if;
  select count(*) filter (where achievement_id in ('green', 'up10')) < 2,
         count(*) filter (where achievement_id in ('green', 'up10', 'u-up50', 'u-double', 'u-100k')) < 5
    into v_hist, v_hist_uni
    from public.achievements where user_id = p_user;
  with
  mem as (
    select m.id, m.market_id, m.joined_at, m.starting_cents, k.kind, k.ends_on,
           m.market_id is not distinct from v_uni as uni
      from public.members m join public.markets k on k.id = m.market_id where m.user_id = p_user),
  uni as (select * from mem where uni),
  -- My side of every trade I'm in (a player is in a league once, so never both sides).
  tr as (
    select t.id, t.market_id, t.athlete_id, t.at, t.shares, t.cents, mm.id as member_id, mm.uni, true as bought,
           t.seller_id is not null as p2p
      from mem mm join public.trades t on t.buyer_id = mm.id
    union all
    select t.id, t.market_id, t.athlete_id, t.at, t.shares, t.cents, mm.id, mm.uni, false, t.buyer_id is not null
      from mem mm join public.trades t on t.seller_id = mm.id),
  -- Shares of the athlete before and after each trade, the next sale of it, and the cheapest a share was bought
  -- for before it.
  pos as (
    select tr.*,
           coalesce(sum(case when bought then shares else -shares end) over before_me, 0) as held_before,
           sum(case when bought then shares else -shares end) over upto_me as held_after,
           min(at) filter (where not bought) over after_me as next_sale,
           min(case when bought and cents > 0 then cents::numeric / shares end) over before_me as cheapest
      from tr
    window upto_me as (partition by member_id, athlete_id order by at, id
                       rows between unbounded preceding and current row),
           before_me as (partition by member_id, athlete_id order by at, id
                         rows between unbounded preceding and 1 preceding),
           after_me as (partition by member_id, athlete_id order by at, id
                        rows between 1 following and unbounded following)),
  -- Different athletes held at once in a league, after each trade.
  held as (
    select at, sum(case when held_before <= 0 and held_after > 0 then 1
                        when held_before > 0 and held_after <= 0 then -1 else 0 end)
             over (partition by member_id order by at, id) as athletes
      from pos),
  -- Holding streaks: one starts at a buy from nothing, or again at a sale that leaves some; it ends at the next sale
  -- of that athlete, or runs on to now.
  streaks as (
    select uni, at as started, coalesce(next_sale, now()) as ended
      from pos where (bought and held_before <= 0) or (not bought and held_after > 0)),
  days as (
    select at, row_number() over (partition by private.eastern_day(at) order by at, id) as nth_that_day,
           dense_rank() over (order by private.eastern_day(at)) as nth_day
      from tr),
  dv as (
    select d.market_id, d.game_id, d.athlete_id, d.cents, p.paid_at, mm.uni,
           sum(d.cents) over (order by p.paid_at, d.market_id, d.game_id, d.athlete_id) as total,
           sum(d.cents) over (partition by mm.id order by p.paid_at, d.game_id, d.athlete_id) as in_league
      from mem mm join public.dividends d on d.member_id = mm.id
      join public.payouts p on p.game_id = d.game_id and p.athlete_id = d.athlete_id),
  dv_games as (
    select g.paid_at, row_number() over (order by g.paid_at, g.game_id) as nth
      from (select game_id, min(paid_at) as paid_at from dv group by game_id) g),
  -- Net worth and place in every league I'm in, as the leaderboard counts them (cash + shares at fair value), added
  -- up for whole leagues at once so a big universal market stays quick.
  flows as (
    select x.member_id, x.athlete_id, sum(x.cash) as cash, sum(x.shares) as shares
      from (select t.buyer_id as member_id, t.athlete_id, -t.cents as cash, t.shares
              from public.trades t where t.market_id in (select market_id from mem) and t.buyer_id is not null
            union all
            select t.seller_id, t.athlete_id, t.cents, -t.shares
              from public.trades t where t.market_id in (select market_id from mem) and t.seller_id is not null) x
     group by x.member_id, x.athlete_id),
  stakes as (
    select f.member_id, f.cash, case when f.shares > 0 then round(f.shares * a.fair_value * 100) else 0 end as value
      from flows f join public.athletes a on a.id = f.athlete_id),
  board as (
    select w.market_id, w.member_id, rank() over (partition by w.market_id order by w.worth desc) as place,
           count(*) over (partition by w.market_id) as players
      from (select m.market_id, m.id as member_id,
                   m.starting_cents + coalesce(s.cash, 0) + coalesce(d.cents, 0) + coalesce(s.value, 0)::bigint as worth
              from public.members m
              left join (select member_id, sum(cash) as cash, sum(value) as value from stakes group by member_id) s
                on s.member_id = m.id
              left join (select member_id, sum(cents) as cents from public.dividends
                          where market_id in (select market_id from mem) group by member_id) d on d.member_id = m.id
             where m.market_id in (select market_id from mem)) w),
  mine as (select b.*, mm.kind, mm.uni, mm.ends_on from board b join mem mm on mm.id = b.member_id),
  -- Value by day, only for leagues I've traded in and only while a badge that needs it is still to earn.
  hist as (
    select mm.uni, mm.starting_cents, h.day, h.value_cents
      from mem mm cross join lateral private.worth_by_day(mm.id) h
     where exists (select 1 from tr where tr.member_id = mm.id)
       and ((mm.uni and v_hist_uni) or (not mm.uni and v_hist))),
  got (id, at, market) as (
    -- Getting started
              select 'first-trade', min(at), null::uuid from tr
    union all select 'first-dividend', min(paid_at), null from dv
    union all select 'limit', min(o.placed_at), null
                from mem mm join public.orders o on o.member_id = mm.id where o.kind = 'limit'
    union all select 'p2p', min(at), null from tr where p2p
    union all select 'universal', min(joined_at), null from uni
    -- Building a portfolio
    union all select 'own5', min(at), null from held where athletes >= 5
    union all select 'own10', min(at), null from held where athletes >= 10
    union all select 'bigbet', case when exists (select 1 from stakes s join mem mm on mm.id = s.member_id
                                                  where s.value >= 2500000) then now() end, null
    -- Dividends
    union all select 'games5', min(paid_at), null from dv_games where nth = 5
    union all select 'bigcheck', min(paid_at), null from dv where cents >= 50000
    union all select 'div5k', min(paid_at), null from dv where total >= 500000
    -- Trading
    union all select 'diamond', min(started + interval '30 days'), null from streaks
                where ended - started >= interval '30 days'
    union all select 'buylow', min(at), null from pos
                where not bought and cheapest is not null and cents::numeric / shares >= 1.2 * cheapest
    union all select 'regular', min(at), null from days where nth_day = 7
    union all select 'busy', min(at), null from days where nth_that_day = 10
    -- Winning
    union all select 'green', min(private.day_end(day)), null from hist where value_cents > starting_cents
    union all select 'up10', min(private.day_end(day)), null from hist where value_cents * 10 >= starting_cents * 11
    union all select 'podium', case when exists (select 1 from mine where place <= 3 and players >= 4)
                                    then now() end, null
    union all select 'top', case when exists (select 1 from mine where place = 1 and players >= 3) then now() end, null
    union all select 'champ', min(private.day_end(ends_on)), null from mine
                where place = 1 and players >= 3 and kind <> 'universal' and ends_on < private.eastern_day(now())
    -- Universal market ($10,000 to start, no end date, no player limit)
    union all select 'u-debut', min(at), (select market_id from uni) from tr where uni
    union all select 'u-up50', min(private.day_end(day)), (select market_id from uni) from hist
                where uni and value_cents * 2 >= starting_cents * 3
    union all select 'u-double', min(private.day_end(day)), (select market_id from uni) from hist
                where uni and value_cents >= starting_cents * 2
    union all select 'u-100k', min(private.day_end(day)), (select market_id from uni) from hist
                where uni and value_cents >= starting_cents * 10
    union all select 'u-income', min(paid_at), (select market_id from uni) from dv
                where uni and in_league >= 100000
    union all select 'u-longhaul', min(started + interval '90 days'), (select market_id from uni) from streaks
                where uni and ended - started >= interval '90 days'
    union all select 'u-top10', case when exists (select 1 from mine where uni and place <= 10
                                                   and players >= 25) then now() end, (select market_id from uni)
    union all select 'u-world1', case when exists (select 1 from mine where uni and place = 1
                                                    and players >= 10) then now() end, (select market_id from uni)),
  added as (
    insert into public.achievements (user_id, achievement_id, earned_at, market_id)
    select p_user, id, least(at, now()), market from got where at is not null
    on conflict do nothing
    returning achievement_id)
  select coalesce(jsonb_agg(achievement_id order by achievement_id), '[]') into v_new from added;
  return v_new;
end $$;

-- For phones: check my achievements now (the Profile tab calls it on opening). Returns the ids newly earned.
create function public.refresh_my_achievements() returns jsonb
  language plpgsql security definer set search_path = '' as $$
begin
  if (select auth.uid()) is null then
    raise exception 'Sign in first.';
  end if;
  return private.award_achievements((select auth.uid()));
end $$;

-- For the robot (secret key only), after each run's payouts: everyone who plays, so badges appear even for players
-- who don't open Profile. A call over the API is stopped after 8 seconds, so it works through players in id order for
-- about 4 seconds and says where it stopped ('next'); the robot calls again from there until 'next' is null.
create function public.award_all_achievements(p_after uuid default null) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare
  u uuid;
  v_players int := 0;
  v_new int := 0;
  v_stop timestamptz := clock_timestamp() + interval '4 seconds';
begin
  for u in select distinct user_id from public.members where p_after is null or user_id > p_after order by user_id loop
    v_players := v_players + 1;
    v_new := v_new + jsonb_array_length(private.award_achievements(u));
    if clock_timestamp() > v_stop then
      return jsonb_build_object('players', v_players, 'new', v_new, 'next', u);
    end if;
  end loop;
  return jsonb_build_object('players', v_players, 'new', v_new, 'next', null);
end $$;

-- ---- Who may do what

revoke all on public.achievements from anon, authenticated;
grant select on public.achievements to authenticated;
grant all on public.achievements to service_role;
revoke execute on function private.worth_by_day(uuid), private.day_end(date), private.award_achievements(uuid, uuid)
  from public, anon, authenticated;
revoke execute on function public.refresh_my_achievements(), public.award_all_achievements(uuid)
  from public, anon, authenticated;
grant execute on function public.refresh_my_achievements() to authenticated;
grant execute on function public.award_all_achievements(uuid) to service_role;
