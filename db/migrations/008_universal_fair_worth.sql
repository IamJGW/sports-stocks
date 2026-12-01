-- 008 (8 Nov 2026): net worth at fair value, the account-value history, and the universal market.
--
-- 1. Net worth = cash + shares x fair value. What selling everything to the market maker right now would bring is
--    still worked out and shown beside it ("sell now"). Fair value comes from the stats, never from trades, so buying
--    a pile of one athlete still can't make anyone look richer: it costs the spread and the lean, and fair value
--    doesn't move. (If prices ever come from the universal market's trades instead, revisit this.)
-- 2. account_history: one row per Eastern day since the member joined, added up from the final rows (trades,
--    dividends, fair_values), so it needs no new table and has history from the first day.
-- 3. One universal market for everyone, besides the leagues: smaller starting cash, no end date, no player cap,
--    every season. Joined with one tap (join_universal), not a code. Every later season is added to it on upload.

-- ---- 1. Net worth at fair value

-- value_cents is now shares x fair value (what net worth counts); sell_cents is what selling every share to the
-- market maker would bring now, walking his price down from the league's holdings, even while he is out.
drop function private.holdings(uuid);
create function private.holdings(p_member uuid)
  returns table (athlete_id text, shares bigint, value_cents bigint, sell_cents bigint)
  language sql stable set search_path = '' as $$
  select h.athlete_id, h.shares,
         round(h.shares * a.fair_value * 100)::bigint,
         private.mm_sell_proceeds_cents(a.fair_value, private.held(m.market_id, h.athlete_id), h.shares,
                                        a.step_shares, mk.mm)
  from (select t.athlete_id, sum(case when t.buyer_id = p_member then t.shares else -t.shares end)::bigint as shares
          from public.trades t where t.buyer_id = p_member or t.seller_id = p_member group by t.athlete_id) h
  join public.athletes a on a.id = h.athlete_id
  join public.members m on m.id = p_member
  join public.markets mk on mk.id = m.market_id
  where h.shares > 0;
$$;

create or replace function public.my_account(p_market uuid) returns jsonb
  language plpgsql stable security definer set search_path = '' as $$
declare
  me public.members := private.me(p_market);
  v_cash bigint := private.cash(me.id);
  v_fair bigint;
  v_sell bigint;
begin
  select coalesce(sum(h.value_cents), 0), coalesce(sum(h.sell_cents), 0) into v_fair, v_sell
    from private.holdings(me.id) h;
  return jsonb_build_object(
    'member_id', me.id, 'display_name', me.display_name, 'starting_cents', me.starting_cents,
    'cash_cents', v_cash, 'set_aside_cents', private.cash_set_aside(me.id),
    'free_cents', v_cash - private.cash_set_aside(me.id),
    'holdings_cents', v_fair, 'net_worth_cents', v_cash + v_fair,
    'holdings_sell_cents', v_sell, 'sell_now_cents', v_cash + v_sell,
    'holdings', coalesce((select jsonb_agg(jsonb_build_object('athlete_id', h.athlete_id, 'shares', h.shares,
        'set_aside', private.shares_set_aside(me.id, h.athlete_id), 'value_cents', h.value_cents,
        'sell_cents', h.sell_cents) order by h.value_cents desc) from private.holdings(me.id) h), '[]'),
    'open_orders', coalesce((select jsonb_agg(to_jsonb(o) order by o.placed_at desc) from public.orders o
        where o.member_id = me.id and o.status = 'open'), '[]'));
end $$;

create or replace function public.leaderboard(p_market uuid) returns jsonb
  language plpgsql stable security definer set search_path = '' as $$
declare me public.members := private.me(p_market);
begin
  return (select coalesce(jsonb_agg(r order by r.net_worth_cents desc, r.display_name), '[]') from (
    select x.member_id, x.display_name, x.joined_at, x.starting_cents, x.cash_cents,
           x.holdings_cents, x.cash_cents + x.holdings_cents as net_worth_cents,
           x.cash_cents + x.sell_cents as sell_now_cents
      from (select m.id as member_id, m.display_name, m.joined_at, m.starting_cents, private.cash(m.id) as cash_cents,
                   coalesce((select sum(h.value_cents) from private.holdings(m.id) h), 0)::bigint as holdings_cents,
                   coalesce((select sum(h.sell_cents) from private.holdings(m.id) h), 0)::bigint as sell_cents
              from public.members m where m.market_id = p_market) x) r);
end $$;
-- The overnight report (public.robot_day) adds up holdings' value_cents too, so its net worth follows unchanged.

-- ---- 2. Account value by day

-- End of each Eastern day: cash after that day's trades and the dividends paid that morning, plus shares held at
-- fair value as the overnight update set it that morning (the latest fair_values row for an earlier day). Today's
-- row uses the current fair value, so it equals my_account's net worth to the cent.
create function public.account_history(p_market uuid) returns jsonb
  language plpgsql stable security definer set search_path = '' as $$
declare
  me public.members := private.me(p_market);
  v_today date := private.eastern_day(now());
begin
  return (
    with mv as (
      select private.eastern_day(t.at) as day, t.athlete_id,
             (case when t.buyer_id = me.id then t.shares else -t.shares end)::bigint as shares,
             (case when t.buyer_id = me.id then -t.cents else t.cents end)::bigint as cash
        from public.trades t where t.market_id = p_market and (t.buyer_id = me.id or t.seller_id = me.id)),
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
    select coalesce(jsonb_agg(jsonb_build_object(
             'day', c.day, 'cash_cents', c.cents, 'holdings_cents', coalesce(w.cents, 0),
             'value_cents', c.cents + coalesce(w.cents, 0)) order by c.day), '[]')
      from cash c left join worth w on w.day = c.day);
end $$;

-- ---- 3. The universal market

alter table public.markets add column kind text not null default 'league' check (kind in ('league', 'universal'));
alter table public.markets alter column created_by drop not null;    -- nobody made the universal market
alter table public.markets add constraint markets_league_has_maker check (kind = 'universal' or created_by is not null);
alter table public.markets drop constraint markets_max_players_check;
alter table public.markets add constraint markets_max_players_check
  check (max_players >= 1 and (kind = 'universal' or max_players <= 20));
create unique index markets_one_universal on public.markets (kind) where kind = 'universal';

-- $10,000 to start (a league gets the season's $100,000): about 200 shares of a $50 athlete, so you build into it.
-- No end date: 31 Dec 9999 keeps every "between starts_on and ends_on" check working without a special case.
insert into public.markets (name, join_code, created_by, starts_on, ends_on, seasons, max_players, starting_cents,
                            mm, kind)
-- Named 'Stat Street Universal' until 1 Dec 2026; renamed in place on live and test the same day.
values ('Sports Stocks Universal', private.new_code(), null, private.eastern_day(now()), date '9999-12-31',
        coalesce((select array_agg(id order by id) from public.seasons where sport <> 'TEST'), '{}'), 1000000, 1000000,
        coalesce((select economy -> 'market_maker' from public.seasons where sport <> 'TEST'
                   order by created_at, id limit 1),
                 '{"spread": 0.04, "lean_per_step": 0.01, "dollars_per_step": 5000}'),
        'universal');

-- A season uploaded later trades in the universal market too. The online tests' pretend season (sport TEST) never
-- does, so test users never show up in it.
create function private.seasons_join_universal() returns trigger language plpgsql security definer
  set search_path = '' as $$
begin
  update public.markets set seasons = array_append(seasons, new.id)
   where kind = 'universal' and new.sport <> 'TEST' and not (new.id = any (seasons));
  return new;
end $$;
create trigger seasons_join_universal after insert on public.seasons
  for each row execute function private.seasons_join_universal();

-- What the Leagues screen shows before you join (you can't read the markets row until you're in it). Null if there's
-- no universal market.
create function public.universal_market() returns jsonb
  language sql stable security definer set search_path = '' as $$
  select jsonb_build_object('market_id', k.id, 'name', k.name, 'starting_cents', k.starting_cents,
           'starts_on', k.starts_on, 'players', (select count(*) from public.members where market_id = k.id),
           'member', exists (select 1 from public.members where market_id = k.id and user_id = (select auth.uid())))
    from public.markets k where k.kind = 'universal';
$$;

create function public.join_universal(p_display_name text) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare mk public.markets; r public.members;
begin
  if (select auth.uid()) is null then
    raise exception 'Sign in first.';
  end if;
  select * into mk from public.markets where kind = 'universal';
  if mk.id is null then
    raise exception 'The universal market isn''t open yet.';
  end if;
  perform private.lock_league(mk.id);
  select * into r from public.members where market_id = mk.id and user_id = (select auth.uid());
  if r.id is null then
    r := private.add_member(mk, p_display_name);
  end if;
  return jsonb_build_object('market_id', mk.id, 'member_id', r.id, 'name', mk.name);
end $$;

-- ---- Who may call what

revoke execute on function private.holdings(uuid), private.seasons_join_universal() from public, anon, authenticated;
revoke execute on function public.account_history(uuid), public.universal_market(), public.join_universal(text),
  public.my_account(uuid), public.leaderboard(uuid) from public, anon, authenticated;
grant execute on function public.account_history(uuid), public.universal_market(), public.join_universal(text),
  public.my_account(uuid), public.leaderboard(uuid) to authenticated;
