-- 012 (1 Dec 2026): index units (INDEXES.md, the 27 Nov design; Justin said yes to all four rules on 27 Nov).
--
-- A player holds an index the way he holds VOO: units of it, one line, one price. Each index (a team with at least 4
-- listed athletes, a division, a conference) is a row in public.athletes marked with index_group, ticker HOU.X. So
-- orders, trades, holdings, the order book, net worth, the leaderboard, account history, check_league and dividends
-- at kickoff all work unchanged. Numbered 012: the old basket-buy 009 never shipped, 010 and 011 are taken, and a new
-- name means no database can mistake it for that old file.
--
--   NAV (the unit's fair value) = sum over members of (shares per unit x member fair value). It starts at $100 and
--     moves only at the overnight update, from fair values, so trading can't push it.
--   Equal weight, reset at every update: each of the n members is NAV / n of the unit. The reset never moves NAV.
--   Dividends pass through game by game: per unit = sum over members of (shares per unit x his per-share payout),
--     paid to whoever held units at that game's kickoff (a payouts row for the index row, so robot_day's own
--     dividend recount covers unit holders).
--   Closed: the market maker is out of every index of a sport from the first kickoff of any of its games until the
--     update processes it (private.mm_out). Waiting orders sleep and can fill after the update, at the new NAV.
--   The market maker prices units as athletes: NAV, the league's unit holdings, step_shares = dollars per step x
--     members at listing / $100, the league's spread (4%). Unit trades never touch any member's price.
--
-- The robot works it all out in Python (engine/indexes.py) and sends it through robot_index_day, which runs 010's
-- robot_day unchanged and then checks the index arithmetic itself before keeping the weights: if SQL and Python
-- disagree, the whole day is refused. research/index_fund_sim.py is the reference.

-- ---- The groups

create table public.index_groups (
  id text primary key,                          -- 'nfl:NFCE', 'nfl:team:DAL', 'nba:WEST'
  sport text not null,                          -- as seasons.sport: NFL, NBA, NHL
  kind text not null check (kind in ('team', 'division', 'conference')),
  code text not null,                           -- the ticker is code || '.X'
  name text not null,
  teams text[] not null,                        -- ESPN team codes, as athletes.team and stat_lines.team
  sort int not null
);
alter table public.index_groups enable row level security;
create policy "signed in can read" on public.index_groups for select to authenticated using (true);

-- From config/divisions.json (python3 tools/index_groups.py); tests/test_indexes.py checks they match.
insert into public.index_groups (id, sport, kind, code, name, teams, sort) values
  ('nfl:AFC', 'NFL', 'conference', 'AFC', 'AFC', array['BAL', 'BUF', 'CIN', 'CLE', 'DEN', 'HOU', 'IND', 'JAX', 'KC', 'LAC', 'LV', 'MIA', 'NE', 'NYJ', 'PIT', 'TEN'], 1),
  ('nfl:AFCE', 'NFL', 'division', 'AFCE', 'AFC East', array['BUF', 'MIA', 'NE', 'NYJ'], 2),
  ('nfl:AFCN', 'NFL', 'division', 'AFCN', 'AFC North', array['BAL', 'CIN', 'CLE', 'PIT'], 2),
  ('nfl:AFCS', 'NFL', 'division', 'AFCS', 'AFC South', array['HOU', 'IND', 'JAX', 'TEN'], 2),
  ('nfl:AFCW', 'NFL', 'division', 'AFCW', 'AFC West', array['DEN', 'KC', 'LAC', 'LV'], 2),
  ('nfl:NFC', 'NFL', 'conference', 'NFC', 'NFC', array['ARI', 'ATL', 'CAR', 'CHI', 'DAL', 'DET', 'GB', 'LAR', 'MIN', 'NO', 'NYG', 'PHI', 'SEA', 'SF', 'TB', 'WSH'], 1),
  ('nfl:NFCE', 'NFL', 'division', 'NFCE', 'NFC East', array['DAL', 'NYG', 'PHI', 'WSH'], 2),
  ('nfl:NFCN', 'NFL', 'division', 'NFCN', 'NFC North', array['CHI', 'DET', 'GB', 'MIN'], 2),
  ('nfl:NFCS', 'NFL', 'division', 'NFCS', 'NFC South', array['ATL', 'CAR', 'NO', 'TB'], 2),
  ('nfl:NFCW', 'NFL', 'division', 'NFCW', 'NFC West', array['ARI', 'LAR', 'SEA', 'SF'], 2),
  ('nfl:team:ARI', 'NFL', 'team', 'ARI', 'Cardinals', array['ARI'], 3),
  ('nfl:team:ATL', 'NFL', 'team', 'ATL', 'Falcons', array['ATL'], 3),
  ('nfl:team:BAL', 'NFL', 'team', 'BAL', 'Ravens', array['BAL'], 3),
  ('nfl:team:BUF', 'NFL', 'team', 'BUF', 'Bills', array['BUF'], 3),
  ('nfl:team:CAR', 'NFL', 'team', 'CAR', 'Panthers', array['CAR'], 3),
  ('nfl:team:CHI', 'NFL', 'team', 'CHI', 'Bears', array['CHI'], 3),
  ('nfl:team:CIN', 'NFL', 'team', 'CIN', 'Bengals', array['CIN'], 3),
  ('nfl:team:CLE', 'NFL', 'team', 'CLE', 'Browns', array['CLE'], 3),
  ('nfl:team:DAL', 'NFL', 'team', 'DAL', 'Cowboys', array['DAL'], 3),
  ('nfl:team:DEN', 'NFL', 'team', 'DEN', 'Broncos', array['DEN'], 3),
  ('nfl:team:DET', 'NFL', 'team', 'DET', 'Lions', array['DET'], 3),
  ('nfl:team:GB', 'NFL', 'team', 'GB', 'Packers', array['GB'], 3),
  ('nfl:team:HOU', 'NFL', 'team', 'HOU', 'Texans', array['HOU'], 3),
  ('nfl:team:IND', 'NFL', 'team', 'IND', 'Colts', array['IND'], 3),
  ('nfl:team:JAX', 'NFL', 'team', 'JAX', 'Jaguars', array['JAX'], 3),
  ('nfl:team:KC', 'NFL', 'team', 'KC', 'Chiefs', array['KC'], 3),
  ('nfl:team:LAC', 'NFL', 'team', 'LAC', 'Chargers', array['LAC'], 3),
  ('nfl:team:LAR', 'NFL', 'team', 'LAR', 'Rams', array['LAR'], 3),
  ('nfl:team:LV', 'NFL', 'team', 'LV', 'Raiders', array['LV'], 3),
  ('nfl:team:MIA', 'NFL', 'team', 'MIA', 'Dolphins', array['MIA'], 3),
  ('nfl:team:MIN', 'NFL', 'team', 'MIN', 'Vikings', array['MIN'], 3),
  ('nfl:team:NE', 'NFL', 'team', 'NE', 'Patriots', array['NE'], 3),
  ('nfl:team:NO', 'NFL', 'team', 'NO', 'Saints', array['NO'], 3),
  ('nfl:team:NYG', 'NFL', 'team', 'NYG', 'Giants', array['NYG'], 3),
  ('nfl:team:NYJ', 'NFL', 'team', 'NYJ', 'Jets', array['NYJ'], 3),
  ('nfl:team:PHI', 'NFL', 'team', 'PHI', 'Eagles', array['PHI'], 3),
  ('nfl:team:PIT', 'NFL', 'team', 'PIT', 'Steelers', array['PIT'], 3),
  ('nfl:team:SEA', 'NFL', 'team', 'SEA', 'Seahawks', array['SEA'], 3),
  ('nfl:team:SF', 'NFL', 'team', 'SF', '49ers', array['SF'], 3),
  ('nfl:team:TB', 'NFL', 'team', 'TB', 'Buccaneers', array['TB'], 3),
  ('nfl:team:TEN', 'NFL', 'team', 'TEN', 'Titans', array['TEN'], 3),
  ('nfl:team:WSH', 'NFL', 'team', 'WSH', 'Commanders', array['WSH'], 3),
  ('nba:EAST', 'NBA', 'conference', 'EAST', 'Eastern Conference', array['ATL', 'BKN', 'BOS', 'CHA', 'CHI', 'CLE', 'DET', 'IND', 'MIA', 'MIL', 'NY', 'ORL', 'PHI', 'TOR', 'WSH'], 1),
  ('nba:ATC', 'NBA', 'division', 'ATC', 'Atlantic', array['BKN', 'BOS', 'NY', 'PHI', 'TOR'], 2),
  ('nba:CEN', 'NBA', 'division', 'CEN', 'Central', array['CHI', 'CLE', 'DET', 'IND', 'MIL'], 2),
  ('nba:SE', 'NBA', 'division', 'SE', 'Southeast', array['ATL', 'CHA', 'MIA', 'ORL', 'WSH'], 2),
  ('nba:WEST', 'NBA', 'conference', 'WEST', 'Western Conference', array['DAL', 'DEN', 'GS', 'HOU', 'LAC', 'LAL', 'MEM', 'MIN', 'NO', 'OKC', 'PHX', 'POR', 'SA', 'SAC', 'UTAH'], 1),
  ('nba:NW', 'NBA', 'division', 'NW', 'Northwest', array['DEN', 'MIN', 'OKC', 'POR', 'UTAH'], 2),
  ('nba:PAC', 'NBA', 'division', 'PAC', 'Pacific', array['GS', 'LAC', 'LAL', 'PHX', 'SAC'], 2),
  ('nba:SW', 'NBA', 'division', 'SW', 'Southwest', array['DAL', 'HOU', 'MEM', 'NO', 'SA'], 2),
  ('nba:team:ATL', 'NBA', 'team', 'ATL', 'Hawks', array['ATL'], 3),
  ('nba:team:BKN', 'NBA', 'team', 'BKN', 'Nets', array['BKN'], 3),
  ('nba:team:BOS', 'NBA', 'team', 'BOS', 'Celtics', array['BOS'], 3),
  ('nba:team:CHA', 'NBA', 'team', 'CHA', 'Hornets', array['CHA'], 3),
  ('nba:team:CHI', 'NBA', 'team', 'CHI', 'Bulls', array['CHI'], 3),
  ('nba:team:CLE', 'NBA', 'team', 'CLE', 'Cavaliers', array['CLE'], 3),
  ('nba:team:DAL', 'NBA', 'team', 'DAL', 'Mavericks', array['DAL'], 3),
  ('nba:team:DEN', 'NBA', 'team', 'DEN', 'Nuggets', array['DEN'], 3),
  ('nba:team:DET', 'NBA', 'team', 'DET', 'Pistons', array['DET'], 3),
  ('nba:team:GS', 'NBA', 'team', 'GS', 'Warriors', array['GS'], 3),
  ('nba:team:HOU', 'NBA', 'team', 'HOU', 'Rockets', array['HOU'], 3),
  ('nba:team:IND', 'NBA', 'team', 'IND', 'Pacers', array['IND'], 3),
  ('nba:team:LAC', 'NBA', 'team', 'LAC', 'Clippers', array['LAC'], 3),
  ('nba:team:LAL', 'NBA', 'team', 'LAL', 'Lakers', array['LAL'], 3),
  ('nba:team:MEM', 'NBA', 'team', 'MEM', 'Grizzlies', array['MEM'], 3),
  ('nba:team:MIA', 'NBA', 'team', 'MIA', 'Heat', array['MIA'], 3),
  ('nba:team:MIL', 'NBA', 'team', 'MIL', 'Bucks', array['MIL'], 3),
  ('nba:team:MIN', 'NBA', 'team', 'MIN', 'Timberwolves', array['MIN'], 3),
  ('nba:team:NO', 'NBA', 'team', 'NO', 'Pelicans', array['NO'], 3),
  ('nba:team:NY', 'NBA', 'team', 'NY', 'Knicks', array['NY'], 3),
  ('nba:team:OKC', 'NBA', 'team', 'OKC', 'Thunder', array['OKC'], 3),
  ('nba:team:ORL', 'NBA', 'team', 'ORL', 'Magic', array['ORL'], 3),
  ('nba:team:PHI', 'NBA', 'team', 'PHI', '76ers', array['PHI'], 3),
  ('nba:team:PHX', 'NBA', 'team', 'PHX', 'Suns', array['PHX'], 3),
  ('nba:team:POR', 'NBA', 'team', 'POR', 'Trail Blazers', array['POR'], 3),
  ('nba:team:SA', 'NBA', 'team', 'SA', 'Spurs', array['SA'], 3),
  ('nba:team:SAC', 'NBA', 'team', 'SAC', 'Kings', array['SAC'], 3),
  ('nba:team:TOR', 'NBA', 'team', 'TOR', 'Raptors', array['TOR'], 3),
  ('nba:team:UTAH', 'NBA', 'team', 'UTAH', 'Jazz', array['UTAH'], 3),
  ('nba:team:WSH', 'NBA', 'team', 'WSH', 'Wizards', array['WSH'], 3),
  ('nhl:EAST', 'NHL', 'conference', 'EAST', 'Eastern Conference', array['BOS', 'BUF', 'CAR', 'CBJ', 'DET', 'FLA', 'MTL', 'NJ', 'NYI', 'NYR', 'OTT', 'PHI', 'PIT', 'TB', 'TOR', 'WSH'], 1),
  ('nhl:ATC', 'NHL', 'division', 'ATC', 'Atlantic', array['BOS', 'BUF', 'DET', 'FLA', 'MTL', 'OTT', 'TB', 'TOR'], 2),
  ('nhl:MET', 'NHL', 'division', 'MET', 'Metropolitan', array['CAR', 'CBJ', 'NJ', 'NYI', 'NYR', 'PHI', 'PIT', 'WSH'], 2),
  ('nhl:WEST', 'NHL', 'conference', 'WEST', 'Western Conference', array['ANA', 'CGY', 'CHI', 'COL', 'DAL', 'EDM', 'LA', 'MIN', 'NSH', 'SEA', 'SJ', 'STL', 'UTA', 'VAN', 'VGK', 'WPG'], 1),
  ('nhl:CEN', 'NHL', 'division', 'CEN', 'Central', array['CHI', 'COL', 'DAL', 'MIN', 'NSH', 'STL', 'UTA', 'WPG'], 2),
  ('nhl:PAC', 'NHL', 'division', 'PAC', 'Pacific', array['ANA', 'CGY', 'EDM', 'LA', 'SEA', 'SJ', 'VAN', 'VGK'], 2),
  ('nhl:team:ANA', 'NHL', 'team', 'ANA', 'Ducks', array['ANA'], 3),
  ('nhl:team:BOS', 'NHL', 'team', 'BOS', 'Bruins', array['BOS'], 3),
  ('nhl:team:BUF', 'NHL', 'team', 'BUF', 'Sabres', array['BUF'], 3),
  ('nhl:team:CAR', 'NHL', 'team', 'CAR', 'Hurricanes', array['CAR'], 3),
  ('nhl:team:CBJ', 'NHL', 'team', 'CBJ', 'Blue Jackets', array['CBJ'], 3),
  ('nhl:team:CGY', 'NHL', 'team', 'CGY', 'Flames', array['CGY'], 3),
  ('nhl:team:CHI', 'NHL', 'team', 'CHI', 'Blackhawks', array['CHI'], 3),
  ('nhl:team:COL', 'NHL', 'team', 'COL', 'Avalanche', array['COL'], 3),
  ('nhl:team:DAL', 'NHL', 'team', 'DAL', 'Stars', array['DAL'], 3),
  ('nhl:team:DET', 'NHL', 'team', 'DET', 'Red Wings', array['DET'], 3),
  ('nhl:team:EDM', 'NHL', 'team', 'EDM', 'Oilers', array['EDM'], 3),
  ('nhl:team:FLA', 'NHL', 'team', 'FLA', 'Panthers', array['FLA'], 3),
  ('nhl:team:LA', 'NHL', 'team', 'LA', 'Kings', array['LA'], 3),
  ('nhl:team:MIN', 'NHL', 'team', 'MIN', 'Wild', array['MIN'], 3),
  ('nhl:team:MTL', 'NHL', 'team', 'MTL', 'Canadiens', array['MTL'], 3),
  ('nhl:team:NJ', 'NHL', 'team', 'NJ', 'Devils', array['NJ'], 3),
  ('nhl:team:NSH', 'NHL', 'team', 'NSH', 'Predators', array['NSH'], 3),
  ('nhl:team:NYI', 'NHL', 'team', 'NYI', 'Islanders', array['NYI'], 3),
  ('nhl:team:NYR', 'NHL', 'team', 'NYR', 'Rangers', array['NYR'], 3),
  ('nhl:team:OTT', 'NHL', 'team', 'OTT', 'Senators', array['OTT'], 3),
  ('nhl:team:PHI', 'NHL', 'team', 'PHI', 'Flyers', array['PHI'], 3),
  ('nhl:team:PIT', 'NHL', 'team', 'PIT', 'Penguins', array['PIT'], 3),
  ('nhl:team:SEA', 'NHL', 'team', 'SEA', 'Kraken', array['SEA'], 3),
  ('nhl:team:SJ', 'NHL', 'team', 'SJ', 'Sharks', array['SJ'], 3),
  ('nhl:team:STL', 'NHL', 'team', 'STL', 'Blues', array['STL'], 3),
  ('nhl:team:TB', 'NHL', 'team', 'TB', 'Lightning', array['TB'], 3),
  ('nhl:team:TOR', 'NHL', 'team', 'TOR', 'Maple Leafs', array['TOR'], 3),
  ('nhl:team:UTA', 'NHL', 'team', 'UTA', 'Mammoth', array['UTA'], 3),
  ('nhl:team:VAN', 'NHL', 'team', 'VAN', 'Canucks', array['VAN'], 3),
  ('nhl:team:VGK', 'NHL', 'team', 'VGK', 'Golden Knights', array['VGK'], 3),
  ('nhl:team:WPG', 'NHL', 'team', 'WPG', 'Jets', array['WPG'], 3),
  ('nhl:team:WSH', 'NHL', 'team', 'WSH', 'Capitals', array['WSH'], 3);

-- ---- Index rows, their updates and weights

alter table public.athletes add column index_group text references public.index_groups;
create unique index athletes_one_row_per_index on public.athletes (season_id, index_group) where index_group is not null;

-- One row per index per overnight update (seq 1 is its listing): the NAV it left and how many members it then held.
create table public.index_updates (
  index_id text not null references public.athletes,
  seq int not null check (seq > 0),
  day date,                                     -- the game day the update processed; null at listing
  at timestamptz not null,                      -- listing, or the moment robot_day processed the games
  nav double precision not null check (nav > 0),
  members int not null check (members >= 0),
  primary key (index_id, seq)
);

-- Shares of each member one unit holds, from that update until the next. An update with no members has no rows.
create table public.index_weights (
  index_id text not null,
  seq int not null,
  athlete_id text not null references public.athletes,
  shares_per_unit double precision not null check (shares_per_unit > 0),
  primary key (index_id, seq, athlete_id),
  foreign key (index_id, seq) references public.index_updates
);

create trigger index_updates_are_final before update or delete on public.index_updates
  for each row execute function private.refuse_change();
create trigger index_weights_are_final before update or delete on public.index_weights
  for each row execute function private.refuse_change();

alter table public.index_updates enable row level security;
alter table public.index_weights enable row level security;
create policy "signed in can read" on public.index_updates for select to authenticated using (true);
create policy "signed in can read" on public.index_weights for select to authenticated using (true);

-- A unit's dividend has no stat line of its own: payouts now need a stat line, or an index row.
do $$
declare c text;
begin
  for c in select conname from pg_constraint
            where conrelid = 'public.payouts'::regclass and contype = 'f'
              and confrelid = 'public.stat_lines'::regclass loop
    execute format('alter table public.payouts drop constraint %I', c);
  end loop;
end $$;
alter table public.payouts add constraint payouts_game_fkey foreign key (game_id) references public.games,
  add constraint payouts_athlete_fkey foreign key (athlete_id) references public.athletes;

create function private.payout_has_a_line() returns trigger language plpgsql set search_path = '' as $$
begin
  if not exists (select 1 from public.stat_lines where game_id = new.game_id and athlete_id = new.athlete_id)
     and not exists (select 1 from public.athletes where id = new.athlete_id and index_group is not null) then
    raise exception 'A payout for % in % has no stat line.', new.athlete_id, new.game_id;
  end if;
  return new;
end $$;
create trigger payouts_need_a_line before insert on public.payouts
  for each row execute function private.payout_has_a_line();

-- mm_out for an index row looks at every game of its season; this keeps that quick.
create index games_unprocessed on public.games (season_id, kickoff) where processed_at is null;

-- ---- Closed while the sport plays

-- The market maker is out of an athlete from his team's kickoff until the overnight update processes the game, and
-- out of an index from the first kickoff of any game of its sport until the update processes it. Set-aside games
-- count: they wait for a good box score. Returns the latest such kickoff, or null when he's in.
create or replace function private.mm_out(a text, t timestamptz) returns timestamptz language sql stable
  set search_path = '' as $$
  select max(g.kickoff) from public.games g join public.athletes x on x.id = a
  where g.season_id = x.season_id and (x.index_group is not null or x.team in (g.home, g.away))
    and g.kickoff <= t and g.processed_at is null and g.status not in ('STATUS_POSTPONED', 'STATUS_CANCELED');
$$;

-- ---- Listing

-- The season's index rows not yet listed, for every group of its sport with members now: a team needs at least 4
-- listed athletes (config/divisions.json), a division or conference at least 1. Each starts at $100, equal weight on
-- today's fair values. Safe to run again; the robot runs it at the start of every run, so a team that reaches 4
-- athletes gets its index then. Returns how many were listed.
create function public.robot_list_indexes(p_season text) returns int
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
    values (v_id, p_season, 'ix-' || replace(g.id, ':', '-'), g.code || '.X', g.name, 'INDEX', g.kind, 'INDEX', 0, 0,
            100, (s.economy -> 'market_maker' ->> 'dollars_per_step')::double precision * v_n / 100, 100, g.id);
    insert into public.index_updates (index_id, seq, day, at, nav, members) values (v_id, 1, null, v_now, 100, v_n);
    insert into public.index_weights (index_id, seq, athlete_id, shares_per_unit)
    select v_id, 1, a.id, 100.0::double precision / (v_n * a.fair_value)
      from public.athletes a where a.season_id = p_season and a.index_group is null and a.team = any (g.teams);
    v_listed := v_listed + 1;
  end loop;
  return v_listed;
end $$;

-- ---- The robot's copy of the season

-- As 005's, but athletes and stat lines leave out index rows (the Milestone 1 code prices athletes only), and
-- 'indexes' carries each index's NAV and current weights (keyed by ESPN id), every double as exact text.
create or replace function public.robot_season(p_season text) returns jsonb
  language sql stable security definer set search_path = '' set extra_float_digits = 3 as $$
  select jsonb_build_object(
    'season', (select jsonb_build_object('id', id, 'sport', sport, 'season', season, 'rate', rate::text,
                                         'economy', economy, 'created_at', created_at)
                 from public.seasons where id = p_season),
    'athletes', (select coalesce(jsonb_agg(jsonb_build_object('espn_id', espn_id, 'ticker', ticker, 'name', name,
                   'team', team, 'pos', pos, 'grp', grp, 'prior_ppg', prior_ppg::text, 'prior_ptg', prior_ptg::text,
                   'start_price', start_price::text, 'step_shares', step_shares::text,
                   'fair_value', fair_value::text) order by id), '[]')
                 from public.athletes where season_id = p_season and index_group is null),
    'groups', (select coalesce(jsonb_agg(jsonb_build_object('name', name, 'multiplier', multiplier::text)
                                         order by name), '[]')
                 from public.groups where season_id = p_season),
    'group_checks', (select coalesce(jsonb_agg(jsonb_build_object('week', week, 'grp', grp, 'actual', actual::text,
                       'promised', promised::text, 'ratio', ratio::text, 'multiplier', multiplier::text)
                       order by week, grp), '[]')
                     from public.group_checks where season_id = p_season),
    'games', (select coalesce(jsonb_agg(jsonb_build_object('espn_id', espn_id, 'week', week, 'kickoff', kickoff,
                'day', day, 'home', home, 'away', away, 'playoff', playoff, 'status', status,
                'processed_at', processed_at, 'set_aside_at', set_aside_at) order by kickoff, id), '[]')
              from public.games where season_id = p_season),
    'stat_lines', (select coalesce(jsonb_agg(jsonb_build_object('game_id', g.espn_id, 'athlete_id', a.espn_id,
                     'team', s.team, 'stats', s.stats, 'points', s.points::text) order by s.game_id, s.athlete_id),
                     '[]')
                   from public.stat_lines s join public.games g on g.id = s.game_id
                   join public.athletes a on a.id = s.athlete_id
                   where g.season_id = p_season and a.index_group is null),
    'indexes', (select coalesce(jsonb_agg(jsonb_build_object('id', x.id, 'ticker', x.ticker, 'name', x.name,
                  'group', x.index_group, 'teams', to_jsonb(ig.teams), 'nav', x.fair_value::text, 'seq', u.seq,
                  'weights', coalesce((select jsonb_object_agg(a.espn_id, w.shares_per_unit::text)
                                         from public.index_weights w join public.athletes a on a.id = w.athlete_id
                                        where w.index_id = x.id and w.seq = u.seq), '{}'))
                  order by x.id), '[]')
                from public.athletes x join public.index_groups ig on ig.id = x.index_group
                cross join lateral (select max(seq) as seq from public.index_updates where index_id = x.id) u
                where x.season_id = p_season));
$$;

-- ---- One overnight update with indexes

-- Checks one update's index arithmetic against what robot_day has just stored, for every index row of the season.
-- prev: the weights before this update. Returns the problems (none: empty).
--   NAV: the index row's new fair value = sum of (shares per unit x member's new fair value) (no members: unchanged).
--   Dividends: per game, the index's payout = sum of (shares per unit x member's per-share payout); none when that
--     is zero.
--   New weights (p_weights): exactly the season's athletes now on the group's teams, each NAV / n of the unit.
create function private.index_problems(p_season text, p_games text[], p_weights jsonb) returns text[]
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
                   when m.index_id is null then 'has a weight but is not a member'
                   else 'is ' || (s.spu * m.fair_value) || ' of the unit, not ' || (m.nav / m.n) end
      from mem m full join sent s using (index_id, athlete_id)
     where m.index_id is null or s.index_id is null
        or abs(s.spu * m.fair_value - m.nav / m.n) > 1e-9 * greatest(1, m.nav / m.n)
    union all
    select 'weights sent for ' || s.index_id || ', which is not an index of ' || p_season from sent s
     where not exists (select 1 from x where x.id = s.index_id))
  select coalesce(array_agg(what order by what), '{}') from (select what from bad limit 20) b;
$$;

-- robot_day (010's, unchanged) and then the indexes, in one transaction. p is robot_day's p plus
-- index_weights: [{index_id, athlete_id, shares_per_unit}], the weights every index holds from this update on.
-- The index rows' NAV, payouts, unit dividends and fair_values rows travel in robot_day's own lists.
create function public.robot_index_day(p_season text, p_day date, p jsonb) returns jsonb
  language plpgsql security definer set search_path = '' as $$
declare
  v jsonb;
  v_games text[];
  v_bad text[];
  v_now timestamptz;
begin
  v := public.robot_day(p_season, p_day, p);
  if coalesce((v ->> 'skipped')::boolean, false) then
    return v;
  end if;
  select array_agg(x) into v_games from jsonb_array_elements_text(p -> 'games') x;
  select max(processed_at) into v_now from public.games where id = any (v_games);   -- robot_day's own moment
  v_bad := private.index_problems(p_season, v_games, p -> 'index_weights');
  if cardinality(v_bad) > 0 then
    raise exception 'Index arithmetic doesn''t match: %', array_to_string(v_bad, '; ');
  end if;
  insert into public.index_updates (index_id, seq, day, at, nav, members)
  select a.id, u.seq + 1, p_day, v_now, a.fair_value,
         (select count(*) from jsonb_to_recordset(p -> 'index_weights') r (index_id text) where r.index_id = a.id)
    from public.athletes a
    cross join lateral (select max(seq) as seq from public.index_updates where index_id = a.id) u
   where a.season_id = p_season and a.index_group is not null;
  insert into public.index_weights (index_id, seq, athlete_id, shares_per_unit)
  select r.index_id, (select max(seq) from public.index_updates where index_id = r.index_id), r.athlete_id,
         r.shares_per_unit
    from jsonb_to_recordset(p -> 'index_weights') r (index_id text, athlete_id text, shares_per_unit double precision);
  return v || jsonb_build_object('indexes', (select count(*) from public.athletes
                                              where season_id = p_season and index_group is not null));
end $$;

-- ---- What a phone reads

-- The Indexes list: every index of the league's sports with its NAV now, the NAV before the last update, its members
-- and whether the market maker is out (closed while its sport plays). Members and weights: index_weights.
create function public.index_list(p_market uuid) returns jsonb
  language plpgsql stable security definer set search_path = '' as $$
declare me public.members := private.me(p_market);
begin
  return (select coalesce(jsonb_agg(jsonb_build_object(
      'athlete_id', x.id, 'ticker', x.ticker, 'name', x.name, 'kind', g.kind, 'sport', s.sport, 'sort', g.sort,
      'teams', to_jsonb(g.teams), 'nav', x.fair_value, 'prev_nav', pu.nav, 'members', u.members, 'seq', u.seq,
      'updated', u.day, 'closed', private.mm_out(x.id, now()) is not null)
      order by s.sport, g.sort, x.name), '[]')
    from public.markets mk
    join public.athletes x on x.season_id = any (mk.seasons) and x.index_group is not null
    join public.index_groups g on g.id = x.index_group
    join public.seasons s on s.id = x.season_id
    cross join lateral (select seq, members, day from public.index_updates where index_id = x.id
                         order by seq desc limit 1) u
    left join lateral (select nav from public.index_updates where index_id = x.id and seq < u.seq
                        order by seq desc limit 1) pu on true
   where mk.id = p_market);
end $$;

-- ---- Who may call what

revoke execute on function private.mm_out(text, timestamptz), private.payout_has_a_line(),
  private.index_problems(text, text[], jsonb), public.robot_list_indexes(text), public.robot_season(text),
  public.robot_index_day(text, date, jsonb), public.index_list(uuid) from public, anon, authenticated;
grant execute on function public.index_list(uuid) to authenticated;
grant execute on function public.robot_list_indexes(text), public.robot_season(text),
  public.robot_index_day(text, date, jsonb) to service_role;
grant select on public.index_groups, public.index_updates, public.index_weights to authenticated;
grant all on public.index_groups, public.index_updates, public.index_weights to service_role;

-- Every season already uploaded gets its indexes now.
select public.robot_list_indexes(id) from public.seasons where sport in ('NFL', 'NBA', 'NHL') order by id;
