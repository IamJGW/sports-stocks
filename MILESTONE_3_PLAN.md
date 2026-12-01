# Sports Stocks, Milestone 3: NBA and NHL join the NFL

Written 2026-11-05, during the friends' test (to 30 Nov). Status: **the offline half is built** on the local branch
`nba-nhl` (not pushed). The database, robot and site parts start on **1 December**, test project first.

## Goal

A league can hold NFL, NBA and NHL athletes, and the nightly robot pays all three sports from ESPN's free public feeds,
with each sport's prices and dividends set by the economy workbook's rules.

**Done when:** a test-project league holds NFL, NBA and NHL athletes, and one robot run pays a real NBA and NHL night
correctly against a hand check.

## Rules while the friends' test runs (to 30 Nov)

- Work only on the `nba-nhl` branch. Nothing is pushed: a push to `main` republishes the site friends are using.
- No migrations, no uploads, no writes to either Supabase project. Only offline tests run.
- `tests/online.py`'s guard (online tests never close the friends' league) stays exactly as it is.

## What's in, what's not

| In Milestone 3 | Left for later |
|---|---|
| ESPN adapters for the NBA and NHL (`adapters/espn_nba.py`, `adapters/espn_nhl.py`) | The NHL's own feed as a backup source |
| 150 listed NBA and 150 listed NHL athletes, priced by the workbook's rules | IPOs for rookies and breakouts (Milestone 4) |
| NBA and NHL dividends per the workbook's Scoring sheet and rates | NBA and NHL play-offs with the playoff boost (April; same as the NFL's) |
| The robot paying all three sports in one run, each sport on its own | Stat corrections for NBA and NHL (as for the NFL: paid once, noted) |
| Leagues trading several sports; the site showing them | MLB (Opening Day 2027) |

## The adapters

Same pattern as Milestone 1, step 3 (`adapters/espn_nfl.py`): one file per sport is the only place that knows ESPN's
layout; it turns a schedule into games and a box score into plain stat lines, checks that the numbers add up, and caches
downloads (`data/espn_nba_2027/`, `data/espn_nhl_2027/`; finished games kept for good, a week's schedule once every game
in it is final). The shared parts (dates, weeks, cache, download) are in `adapters/espn_daily.py`.
`adapters/feeds.py` picks the adapter for a season id (`nfl-2026`, `nba-2027`, `nhl-2027`).

**Weeks.** The NFL has numbered weeks; the NBA and NHL play daily. The rest of the game (the weekly group re-check, the
hand-check workbooks) thinks in weeks, so these sports get game weeks of seven Eastern days, Monday to Sunday, from the
Monday of opening week (NBA: 19 Oct 2026, opening night Tue 20 Oct; NHL: 28 Sep 2026, ESPN's first regular-season
night Tue 29 Sep; both checked 1 Dec). ESPN refuses a date range, so a week's schedule is one request a day, up to
the day after today. A game is in the week of its Eastern tip-off date.

**What the schedule leaves out.** Pre-season and play-off games (season type not 2) and games where neither side is one
of the league's teams (the All-Star game). A game with exactly one unknown team **stops the run**: a renamed team would
otherwise go unpaid without anyone noticing.

**NBA stat line:** points, rebounds, assists, steals, blocks, turnovers, threes made, double-double, triple-double (the
last three weigh 0 in today's workbook but are read, so a lever change needs no code). Checks before paying: each
athlete's points = 2 x field goals + threes + free throws; rebounds = offensive + defensive; the athletes add up to the
team totals; the athletes' points add up to the final score; every number in a believable range. A player who didn't
play has no line and pays nothing.

**NHL stat line:** goals, assists, shots, power-play goals and assists, wins, goals against, saves, shutouts.
- Goals, assists and shots come from the skaters' rows; goals against and saves from the goalies' rows.
- Power-play points come from the scoring plays, since the box score has no column for them. Each skater's goals and
  assists must match the scoring plays he's named in, and each team's goals (plus one for a shoot-out win) must match the
  final score. Shoot-out goals don't count as goals.
- **Win:** the winning team's goalie with the most ice time. The NHL credits the goalie in net for the winning goal, so
  when a winning team used two goalies the parse leaves a note for the hand check.
- **Shutout:** a goalie who played his team's whole game alone and let in nothing.
- Each goalie's saves must equal shots against minus goals against.

Any failed check stops that sport's day; nothing is paid for it until it's fixed or the game is set aside
(`tools/nightly.py --online --set-aside nba-2027:<game id>`).

**Not yet checked against a real feed.** There was no network access for this half, and no real NBA or NHL box score
was saved in this project. The test files `tests/fixtures/nba_game_900000101.json` and `nhl_game_900000201.json` are
**hand-written in ESPN's shape** (each says so in its `_note`). The first 1 December step checks the adapters against
real downloads. Most likely to need a fix:
1. the scoreboard's date-range request (`dates=YYYYMMDD-YYYYMMDD`) and the season year on each event;
2. NHL: the section names (forwards, defenses, goalies), column names, and above all how scoring plays name the
   scorer, the assists and power-play strength. If ESPN's summary doesn't carry strength, every NHL day stops.
   Fallback (my call, then flagged): read power-play points from the NHL's own free feed; if that's not quick, set
   the two power-play weights to 0 in the workbook (they are 0.5 each, a small part of a skater's points) and
   re-export;
3. NBA: whether ESPN's team totals for rebounds and turnovers include team (non-player) ones;
4. opening-week Mondays and the last schedule week of each sport.

## The athlete lists

`python3 tools/seed_season.py nba` (and `nhl`) lists the athletes and builds the save the season is uploaded from.
The rule is the workbook's, one season on, exactly as Milestone 1 did for the NFL: the top 150 by fantasy points per
game in **2025-26** (`data/nba_2026.csv`, `data/nhl_2026.csv`; ESPN names a season by the year it ends) with at least
25 games. The lists are in `data/listed_nba_2027.csv` and `data/listed_nhl_2027.csv` (open them in Excel).

| | Listed | Dividend rate ($ per point per share) | Average start price |
|---|---|---|---|
| NBA | 150 | 0.01335 | $50.00 |
| NHL skaters | 125 | 0.11621 | $54.59 |
| NHL goalies | 25 | 0.11621 | $27.05 |

The workbook's 2024-25 listing had about 33 goalies; on 2025-26 the same rule lists 25. Nothing to change: the goalie
group's own lean and repeat factors already price them.

**Tickers never repeat across the three sports** (the NBA avoids the NFL's tickers; the NHL avoids both), so a league
trading all three shows each once. The NFL's are read from the Mac's NFL save, which is what was uploaded.

Online season ids: `nba-2027` and `nhl-2027`.

## Pricing and dividends (from the workbook, not re-decided)

- **Scoring:** the workbook's Scoring sheet, via `config/economy.json`: FanDuel-style for the NBA (points 1, rebounds
  1.2, assists 1.5, steals 3, blocks 3, turnovers -1); for the NHL goals 3, assists 2, shots 0.5, power-play goals and
  assists 0.5 more, wins 4, goals against -1, saves 0.15, shutouts 2.
- **Rate:** one per sport, set so the average listed athlete is expected to pay 2% of a $50 price a week: 25 NBA weeks
  of 82 games, 27 NHL weeks of 82 games.
- **Groups:** NBA (one group), NHL skaters, NHL goalies, each with the workbook's lean and repeat factors; the weekly
  re-check runs after each game week, as for the NFL.
- **One fix:** the "promise by week" row on the Live Rules sheet is the NFL's (weeks 1-18, with a light week 18). It was
  being applied to every sport; the NBA and NHL now promise the same share every week. NFL behaviour is unchanged.
- **Dividends, record time, rounding, never negative, paid once:** unchanged from Milestones 1 and 2.

## How the robot pays three sports

`tools/nightly.py --online` now runs every season in `config/online.json`'s `"seasons"` list (or the single
`"season"`, as today), one after the other (`engine/robot.py`, `run_all`). Each sport runs exactly as the NFL does now:
its own in-memory copy, its own schedule, its own days, its own status row. **A sport that stops doesn't hold back the
others:** a bad NHL box score stops the NHL's day and the run reports a failure (GitHub emails), but the NFL and NBA
are still paid. `--season nba-2027` or `--season nba-2027,nhl-2027` runs just those.

**Found while building, to fix on 1 December (database and site):**
1. **Reports would overwrite each other.** `robot_day` writes one report per league per day, keyed on (league, day). In
   a league trading three sports, the NHL's report for a day would replace the NBA's and NFL's. Migration 010 (007-009 are taken) changes the
   key to (league, day, season) and the Report screen shows each sport's part. Needed before any league holds two sports.
2. **The site knows one season.** `web/config.js` has `season: "nfl-2026"`, and the Market screen, athlete list, league
   creation and robot banner read only that one. They need to read the league's `seasons` and show a sport filter.
3. **Leagues pick one season.** `create_league` takes one season. New leagues should get all three; an existing league
   (the friends') needs a way to add NBA and NHL, which changes their game, so that's a Justin decision (below).
4. **Schedule requests.** Each run asks for every not-yet-final week: about 25 NBA and 27 NHL requests a run, four runs a
   morning. Fine for ESPN's free feed so far, but worth trimming to the current and next week if it is ever slow.

## Tests

Offline, on this branch (run as `python3 tests/run.py` minus the `test_online_*` files, which weren't run; that's
**90 offline tests, all passing**: the 56 that existed, plus 34 new):

- `tests/test_adapter_nba_nhl.py` (21): both box scores parse and add up; fantasy points by hand (Jokic 69.8, Doncic 65.8,
  McDavid 14.0, Ingram 4.7, Wedgewood 0); a player who didn't play gets no line; tampered points, goals and saves are
  caught; a missing column stops rather than paying 0; shutout; shoot-out goal; two goalies leaves a note; no scoring
  plays stops; the week arithmetic; offline reads only saved copies; the wrong season or a renamed team stops.
- `tests/test_seed_season.py` (6): 150 each, the workbook's pricing rule, goalies and skaters, tickers unique across all
  three sports, the saved lists match the code, the save uploads as its own season.
- `tests/test_robot_three_sports.py` (7): the real robot code pays an NFL day (a real ESPN game), an NBA night and an
  NHL night in one run, to the cent against hand-worked points, into an in-memory stand-in for the database
  (`tests/fake_project.py`) that refuses dividends the way `robot_day` does; a holder who bought after midnight isn't
  paid; an NFL-only league gets only NFL; running twice pays nothing twice; a bad NHL box score stops only the NHL; a
  season missing from the database stops only itself; the NFL promise curve isn't applied to the NBA.

On 1 December the online tests run again (all 108 existing, with the guard), plus a new online robot test for a
three-sport league on the pretend seasons.

## Order of work

| Step | When | What | Model |
|---|---|---|---|
| 1 | 5 Nov (done) | This plan; both adapters with offline tests; athlete lists and seeding tool; robot paying three sports, offline tests | Opus medium |
| 2 | 1 Dec | Download one real NBA and one real NHL night (box scores and that week's scoreboard: a few small ESPN downloads; Justin's Milestone 1 OK for ESPN fetches was given for that milestone, so confirm it carries over). Save them as test files next to the hand-written ones, run the adapters on them, fix what differs (list above) | Opus medium |
| 3 | 1 Dec | Migration 010 (reports per sport; `create_league` with several seasons; a function to add a season to a league), on the **test** project only, with tests | Opus medium |
| 4 | 1 Dec | Seed the test project: `python3 tools/seed_season.py nba`, `... nhl`, then `python3 tools/upload_season.py test --save save/nba-2027.sqlite` and the same for `nhl-2027`. A test league with all three seasons | Opus medium |
| 5 | 1-2 Dec | One robot run on the test project with `--season nfl-2026,nba-2027,nhl-2027`; it catches up NBA and NHL from opening night. Hand check one real NBA and NHL night (`tools/hand_check.py --online`, extended to take a season) to the cent. **This is the "done when"** | Opus medium |
| 6 | 2-4 Dec | Site: league seasons, sport filter on the Market screen, per-sport report and banner | Sonnet medium |
| 7 | After 6 | Add `"seasons": ["nfl-2026", "nba-2027", "nhl-2027"]` to `config/online.json`; merge `nba-nhl` to `main` and push (republishes the site) | Sonnet low |
| 8 | Later, Justin's OK | **Live:** if the live switch has run by then, the same migration 010, season upload and robot seasons on the live project, each part with Justin's OK, as in Milestone 2's switch | Opus medium |
| 9 | After 8 | Friends beta with three sports; a tester survey for the round (Games_Dev/CLAUDE.md) | Sonnet medium |

Steps 2-5 move play money, so they stay on Opus. Step 6 follows the settled site pattern.

## Decisions for Justin (not needed until December)

1. **Add NBA and NHL to the friends' existing league, or start a fresh three-sport league?** Recommendation: add them
   on the day the beta opens, with a note in the league. Everyone keeps their NFL holdings and cash, and the new sports
   are just more athletes to buy. If unanswered, new leagues get three sports and the existing league stays NFL only.

## Progress

**2026-11-05, offline half** (Opus; branch `nba-nhl`, nothing pushed, no database touched). New: `adapters/espn_daily.py`,
`espn_nba.py`, `espn_nhl.py`, `feeds.py`; `tools/seed_season.py`; `data/listed_nba_2027.csv`, `listed_nhl_2027.csv`;
four hand-written fixtures; `tests/fake_project.py` and three test files. Changed: `engine/robot.py` (`run_all`),
`engine/nightly.py` (the NFL promise curve for the NFL only), `engine/ledger.py` (`create_game` can avoid other sports'
tickers), `tools/nightly.py` (several seasons). 90 offline tests pass; the online tests were not run.

**2026-11-08, team games counted per game** (Opus; branch `nba-nhl`, nothing pushed, no database touched).
`nightly.season_so_far` counted a team's games by game *week* while adding up every game's points, so in the NBA and
NHL (3-4 games a week) an athlete who scored exactly his prior in every game rose about 40% (NBA, 3 games) to 60%
(NHL, 4 games) after one week, and each group's re-check saw roughly 3-4x its promise (so the multiplier would have
climbed by the maximum step every week). It now counts every team game, and each game is promised its week's share
(1 in the NBA and NHL). The NFL plays one game a week, so nothing changes there: on a copy of the local save (weeks
1-9, 120 athletes) team games, points, promises, fair values and re-checks are identical before and after. Also: an
athlete's "last team" is now taken in kickoff order, and a mid-week trade counts that whole week for his newer team.
New test `TeamGamesPerGame` in `tests/test_robot_three_sports.py` (failed before, passes now). 94 offline tests pass;
online tests not run. Not changed: `research/availability.py` (an NFL-only study that copies the old per-week rule).

**2026-11-08, sandbox populated: NBA, NHL and a bigger NFL list** (Opus; branch `nba-nhl`, nothing pushed; SANDBOX
only, the playtest server untouched). Asked by Justin: put NBA and NHL athletes on the sandbox, add a sport filter, and
list more NFL players, picked by a preseason top-300 list so rookies and players with a poor 2025 who were expected to
matter get in.
- **NFL list** (`tools/seed_nfl.py`, `data/listed_nfl_2026.csv`): the 120 listed today, unchanged (ticker, prior,
  start price; the season keeps its rate), plus the first 240 QB/RB/WR/TE in ESPN's preseason PPR draft ranks
  (`tools/fetch_nfl_preseason.py` -> `data/nfl_preseason_2026.csv`; a top-300 board holds about 240 once kickers and
  defenses are out). 252 in all, 132 added (about 40 rookies). Tried first: RotoWire's top 300 (February, before the
  draft) and FantasyPros/4for4 (paywalled or blocked); ESPN's ranks skip numbers (players since dropped), hence "first
  240 in order" rather than "rank 300 or better".
- **Added athletes' prices:** ESPN's week-1 projection (made before kickoff, rescored at half a point a catch), scaled
  per group by the listed 120's prior over their own ESPN projection (QB 0.74, RB 0.80, WR/TE 0.76): ESPN projects a
  healthy game, the game's prior counts missed games and fall-back. Without the scale a rookie RB started at $70.83,
  next to Bijan. 13 with no week-1 number (hurt) take the median of the 6 nearest at their position.
- **Replay:** the robot's own code on the cached box scores, through 5 Nov (same as the Mac). The 120's 742 stat lines
  and payouts match the Mac's save exactly; their fair values move 1.3% at most (bigger group re-checks). Games and
  payouts the Mac paid keep its times (the old midnight rule before 18 Oct); added athletes' payouts use kickoff.
- **Sandbox upload:** `upload_season.py live --save save/sandbox/nfl-2026.sqlite --refresh` (new `--refresh`, live
  only: also overwrites derived fair values and group re-checks; payouts are final in the database). NBA and NHL
  saves uploaded as built (150 each; NBA tickers changed where the new NFL ones took them, e.g. LeBron is LJAME).
  The universal market picked up both by its trigger; "Sandbox league" is still NFL only (the reports key, step 3,
  comes first). **Known:** `--check` shows 4 differences, the 120's payouts in the 5 Nov game, stored with replay
  times by a first upload that stopped part-way; nobody holds anything from them and payouts can't be edited.
- **Not yet on the sandbox:** NBA and NHL games. Their schedule and box scores come from the robot's first NBA/NHL run
  (step 2 above, ESPN downloads that need Justin's OK), so those athletes show start prices and no games.
- **Site** (`web/app.js`, `web/style.css`): the athlete list is every season the league trades; with more than one
  sport, sport chips with counts (All sports / NFL / NBA / NHL), and each sport's position chips (NBA guards, forwards,
  centers; NHL centers, wings, defense, goalies); the athlete page reads its own season's games and rate; the header
  names the league's sports. A one-sport league looks as before. Checked on the sandbox site with the real athletes
  (552) and a stand-in league; not checked signed in.
- Tests: `tests/test_seed_nfl.py` (11). 105 offline tests pass; online tests not run.

**2026-12-01, real feed checked; migration 010 written, not applied** (Opus; worktree `~/Games_Dev/sports-exchange-nbanhl`,
branch `nba-nhl`, nothing pushed, no database written).
- **Step 2 done.** Downloaded one real NBA night (Sun 29 Nov, 10 games) and NHL night (Sat 28 Nov, 13 games), saved in
  `tests/fixtures/real/` (cut to header, box score and scoring plays). Every game parses with no problems: NBA team
  totals match the players (no team rebounds or turnovers in ESPN's totals row), NHL goals, assists and saves add up,
  two overtime games fine. Found and fixed: (1) ESPN answers a date-range scoreboard with 400, so a week is now read
  one day at a time (at most about 8 requests a sport a run once past weeks are saved; plan point 4 is solved by the
  same change); (2) the NHL season started Tue 29 Sep, not in the week of 5 Oct, so week 1 moved to Mon 28 Sep (it
  would have left a week of games unpaid). **NHL power-play strength is in ESPN's scoring plays** ("Power Play",
  "Even Strength", "Empty Net", "Shorthanded"): no fallback needed. Not yet seen on a real feed: a shoot-out.
- `tests/test_real_night.py` runs that real night through the real robot code (fake database) and pays Wembanyama
  82.5, Jokic 42.6, Rantanen 8.5, Heiskanen 13.5, Oettinger 5.25 and Vasilevskiy 5.4 points to the cent, worked by
  hand from the box-score rows.
- **Step 3 written, not applied:** `db/migrations/010_seasons_per_league.sql` (reports per sport; create_league with
  several seasons beside the unchanged one-season version; add_league_season, secret key only). robot_day keeps its
  signature and differs from 007's in exactly the report insert (a test checks this), so the robot on `main` keeps
  working after it. The site creates a several-sport league when `web/config.js` lists `seasons`, and the Report screen
  shows each sport's report. Not applied because the test project's access token is refused (401) and the live switch
  on 2 Dec checks the test project first: apply after the switch with `python3 tools/db.py test push` from this branch.
  No Postgres on this Mac, so the SQL itself has not been run anywhere yet.
- **Steps 4-5 waiting:** seeding NBA/NHL on the test project would also add them to the test project's universal market
  (008's trigger) the day before the switch's online check, so they wait until after the switch. Justin's decision on
  the friends' league is a gate in `studio/portfolio.json` (`stat-street-nba-nhl-friends-league`).
- Tests: 112 offline tests run, 111 pass; the 1 error and 11 skips need files kept only in the main checkout (the
  rebuilt economy workbook and `save/`). Online tests not run.


**2026-12-01 (afternoon), steps 3-5 on the test project: done** (Opus; worktree `~/Games_Dev/sports-exchange-nbanhl`,
branch `nba-nhl`; TEST project only, live untouched, nothing pushed).
- **Merged `main` (`73a69d7`)** into `nba-nhl` (`2b0f568`): main's new look, team moves, dark only, 008's "Sports Stocks
  Universal". `web/app.js` keeps main's screens plus several-sport league creation; the Report screen keeps main's
  weekly view and heads each sport's day "NBA: games on ..." when a league trades several. `tools/nightly.py` keeps
  `run_all` and passes main's new `rosters` flag through to each season (only the NFL feed has rosters).
- **Step 3:** `python3 tools/db.py test push` applied 010; safety check passed.
- **Step 4:** `seed_season.py nba|nhl` rebuilt both saves (identical to the 8 Nov sandbox build, tickers included);
  `upload_season.py test` for both, read back exact. Test league **"Three sports test"**
  (`b586554e-7ce0-4127-8277-6e7861ec55ff`, code HKKVM5) made by a signed-in test phone with 010's
  `create_league(name, seasons[], ...)`: NFL, NBA and NHL. So that a past night can pay it, its start was moved to 27 Nov
  and two players (Ann, Ben = tester01/02) were given market-maker buys at 27 Nov 10:00 Eastern by SQL, each with a
  filled order and priced by the database's own `mm_buy_cost_cents`; `check_league` clean.
- **Alpha Test League** (closed 1 Dec 07:51, NFL only): snapshot of the league, members' cash, trades, orders,
  dividends and reports before and after all robot runs: identical. It can't be paid: it trades only `nfl-2026`,
  already paid through 30 Nov, and it is already closed.
- **Step 5:** robot `--season nfl-2026,nba-2027,nhl-2027`. NFL: nothing new (plus the Daniel Jones team move on test).
  NBA: caught up 20 Oct-30 Nov in that run (303 games). NHL stopped twice on real feed quirks, fixed and resumed:
  1. *Goals with no shot.* ESPN records an own goal (credited to the last attacker, not a shot on goal) with play text
     that has no shot type: ", assists: none" or "Jack Roslovic Goal (5), assists: none". The goalie's saves are then
     one more than shots against minus goals against (Lankinen 1 Oct, Jarry and Vejmelka 24 Oct). Now allowed, one per
     such goal his team let in, with a note; anything else still stops the day (`034c0d0`, `67b02ea`).
  2. *Teams with no listed athlete.* NHL 2026-27 lists nobody on Calgary or Vancouver, so CGY at VAN (3 Oct) named no
     listed athlete. The check now applies only when a team has one (`8585800`).
  Then NHL caught up 29 Sep-30 Nov (435 games). All three status rows clean; no NBA/NHL game before today unpaid.
- **Hand check, to the cent** (scratchpad script; points from `tests/test_real_night.py`, rate from the season):
  NBA 29 Nov: Wembanyama 100 sh x 82.5 = $110.11, Jokic 40 sh = $22.74 and 25 sh = $14.21; NHL 28 Nov: Rantanen
  60 sh x 8.5 = $59.26 and 15 sh = $14.82, Heiskanen 30 x 13.5 = $47.06, Oettinger 20 x 5.25 = $12.20, Vasilevskiy
  10 x 5.4 = $6.28. Database points equal the hand points; no other dividends those nights. Reports: one per sport
  per day (010's key works).
- Honest caveat on "one robot run": the NBA night was paid in the all-three-sports run; the NHL night in the resumed run
  after the two fixes. The offline `test_real_night` pays both nights in one `run_all`.
- **NHL weeks (27 vs ESPN's 28):** left at 27. The rate multiplies by weeks and fair value divides by them, so prices
  don't move; 28 would only raise every NHL dividend 3.7% (about 1.93% a week now instead of 2%). Not worth a change
  mid-season; revisit with the workbook for 2027-28.
- **Tests:** offline 134 of 134 (with the workbook, `save/` and the NFL box scores copied from the main checkout, not
  committed). Full `tests/run.py` on the test project with 010: 192 of 192, none skipped. Browser flows on a copy of
  `web/` pointing at the test project (`--web`): 32 of 34, B11 wrote its pretend reports with the old (league, day) key;
  fixed to (league, day, season), then B11 passes at both sizes, so 34 of 34. Alpha Test League checked again after the
  suite and flows: unchanged.
- **Not checked:** the site's several-sport screens signed in, in a browser, against this league (the sport filter was
  seen on the sandbox on 8 Nov; the Report screen's per-sport headings only in code). That belongs with step 6.
- **Next:** step 6 (site, Sonnet medium), then step 7. Step 8 (live) needs Justin's OK, see below.

### Step 8 on live: what it needs from Justin (written 1 Dec)

Order matters, because live's universal market picks up every uploaded season at once (008's trigger) and its banner
warns about any of its seasons' unpaid games.
1. **Steps 6-7 first** (no OK needed beyond the usual): site screens checked, `config/online.json` gets
   `"seasons": ["nfl-2026", "nba-2027", "nhl-2027"]`, version tags bumped on `app.js`/`style.css`, `nba-nhl` merged to
   `main` and pushed. That also ships the two NHL feed fixes the live robot needs.
2. **OK 1 (one yes covers a-c, done back to back, about 20 minutes):** (a) `python3 tools/db.py live push` applies 010
   (reports per sport; the running robot's `robot_day` keeps its signature, so nothing breaks in between); (b)
   `upload_season.py live --save save/nba-2027.sqlite` and the same for `nhl-2027`; the universal market trades them
   from that moment; (c) start the robot by hand on GitHub: its first run catches up about 740 NBA and NHL games from
   ESPN (about 10 minutes here) and pays nobody, since no live league holds them yet.
3. **OK 2, Justin's call:** add NBA and NHL to his new live league with `add_league_season` (secret key only). It
   changes that league's game: same cash, more athletes to buy. Needs the league's name or id. If unanswered, his
   league stays NFL only and the universal market carries all three.

**2026-12-01 (later): merged `main` again (`0e40723`: Profile tab, Dark / Light / Match my phone, bigger NFL list on live)**
as `2eceecf`. `listed_nfl_2026.csv` is main's; the NBA and NHL lists still avoid all 252 NFL tickers (rebuilt,
unchanged). Offline 134 of 134; browser flows on the test copy 34 of 34 (B11 on 010's key). Step 7 must bump the
`?v=` tags in `index.html`, since this branch's `app.js` differs from what `20261201c` serves.

**2026-12-01 (evening): steps 6-7 ready, step 8 stopped before the first live change.**
- Merged `origin/main` (`a31ca0c`, achievements, 011) as `4cf271f`. 011 doesn't touch `robot_day`, reports or
  `create_league`, so 010 and 011 apply in either order (test has 010 then 011; live has 011 and waits on 010). The
  robot calls main's achievements step once per sport (harmless: inserts are `on conflict do nothing`).
- Step 6: the several-sport screens checked signed in on the test project (tester41 "Cal", who joined Three sports test
  and bought WEMBA, RANTA and GIBBS through real `place_order` calls), desktop and iPhone: sport chips with counts,
  NBA filter, NHL position chips, athlete page, holdings across three sports, the report's "NBA: games on" / "NHL:
  games on" headings, the three sport boxes on league creation (sized up for phones). tester01 can't be used for this:
  it belongs to over 1,000 old test leagues and the app's league list stops at Supabase's 1,000-row cap.
- Step 7 (`26dd922`): `config/online.json` and `web/config.js` list the three seasons; `?v=` tags `20261201e`. The robot
  now reads only schedule weeks with something unpaid or no games yet, plus this week on: with no saved ESPN copies
  (as on GitHub) a run took 22 s and read only the current week per sport, instead of every past day.
- On the test project `award_all_achievements` hits the statement timeout (test users belong to thousands of
  leagues); check the live robot's log for "Achievements not awarded" after the first three-sport run.
- Tests: offline 142 of 142, full suite 200 of 200, flows 34 of 34.
- **Live:** read-only pre-checks done (only `nfl-2026` with 252 athletes; Universal and Beta Test League NFL only; last
  four robot runs green; no NBA/NHL ticker collides with live's). `tools/db.py live push` was refused by this session's
  permission check: Justin's go-ahead reached it through another session. Nothing on live changed; `nba-nhl` not pushed.

Runbook for step 8, in this order (from `~/Games_Dev/sports-exchange-nbanhl`, branch `nba-nhl`):
1. `python3 tools/db.py live push` (applies 010 only), then `python3 tools/db.py live status` (safety check).
2. `python3 tools/upload_season.py live --save save/nba-2027.sqlite`, the same for `nhl-2027` (each reads back exact).
3. `python3 tools/nightly.py --online --target live --season nba-2027,nhl-2027 --quiet` (catch-up from saved box
   scores; pays nobody yet). Expect exit 0 and both status rows clean.
4. `git fetch origin && git merge-base --is-ancestor origin/main nba-nhl && git push origin nba-nhl:main`, then check
   the Pages deploy serves `app.js?v=20261201e` with this branch's bytes; `gh workflow run nightly.yml` and watch it
   go green.
5. `add_league_season` for Beta Test League (`085fb4eb-40ab-4de9-b08b-e3aef71a58cd`) with `nba-2027` and `nhl-2027`
   (secret key); the universal market already gets them from 008's trigger at step 2. Then `check_league` on both.

**2026-12-01, 19:25-19:35 UTC: step 8 done on live** (Justin's yes typed in this session: "Yes, go live").
1. `tools/db.py live push`: 010 applied after 011; safety check passed; reports keyed (market_id, day, season_id);
   both `create_league` versions and `add_league_season` present.
2. `upload_season.py live` for `nba-2027` and `nhl-2027`: 150 each, read back exact; rates as on test; the universal
   market picked both up; no ticker repeats across the 552 athletes.
3. Catch-up from the Mac (saved box scores): exit 0; 303 NBA and 435 NHL games paid, none before today unpaid; nobody
   held them, so no dividends. Live equals test: all 300 fair values identical, 5,730 payouts with the same total.
   No "Achievements not awarded" on live.
4. `nba-nhl` fast-forwarded onto `main` (`a31ca0c..dda3284`) and pushed. Pages deploy green; `index.html`, `app.js`,
   `me.js`, `style.css`, `rules.css` and `config.js` on the site match the branch byte for byte. Robot started by hand
   on GitHub (run 46727045132): green, "seasons nfl-2026, nba-2027, nhl-2027", nothing new to pay.
5. `add_league_season` for Beta Test League: now NFL, NBA, NHL. `check_league` clean on it and on the universal market.
Not checked: the live site signed in (flows never run against live); Justin will see it on his phone.
Next: step 9, friends' beta with three sports and a tester survey.
